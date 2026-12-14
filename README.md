# Campus Concierge

Implementation of **ITS-SAD-CC-001 Campus Concierge** (Smart TVET platform, application 1): a WhatsApp, SMS and
student-app assistant that answers from approved College content, shows students their own live status
(fees, funding, stipend, timetable, results, registration) after identity verification, and hands over to a staff
service desk with queues, SLAs and an audit trail.

Every external system (SIS, finance, NSFAS, StipendSecure, WhatsApp Business Platform, SMS aggregator, AI gateway,
Keycloak, Cerbos, ClamAV, object storage) sits behind a port with an in-repo fake, so the whole system runs locally
**without credentials and without calling any real service**. Integration points are listed in
`docs/integration-points.md`.

## Layout

```
backend/
  migrations/            Alembic; 0002 is the specification's appendix 17.1 DDL verbatim, 0003 holds additions
  src/concierge/
    api/                 FastAPI routers: student, service desk, knowledge, webhooks, developer simulator
    modules/             identity, consent, conversation (engine, flows, wording), channels (adapters, inbound,
                         outbound), knowledge (workflow, hybrid search), selfservice (status tools), ticketing
                         (routing, SLA engine, desk operations), nlu (redaction, safety)
    integrations/        ports and fakes for source systems, messaging, AI gateway, documents
    shared/              db + row-level security, crypto, audit hash chain, outbox/inbox events, jobs, authz
    workers/             jobs, schedule, event consumers, Celery app
    seed.py              synthetic seed data (no real people)
  tests/                 unit (SLA property tests, domain rules) and integration journeys J-01..J-05, J-10
web/desk/                staff service desk (React, Vite, TanStack Query, Tailwind)
  src/pages/             Inbox (A-01), Ticket workspace (A-02), Wallboard (A-04), Routing (A-05),
                         Canned replies (A-06), Phone simulator (local only)
web/student/             student app, an installable PWA (React, Vite, vite-plugin-pwa)
  src/pages/             Sign-in (S-02), Home (S-03), status pages (S-04..S-08), Chat (S-01), Requests (S-09),
                         Bookings (S-10), Documents (S-11), Notices (S-12), Surveys (S-13), Profile (S-14),
                         public document verification
docs/                    decisions (ASSUMED values), deviations from the specification, integration points
docker-compose.yml       PostgreSQL 16 with pgvector for local runs
Makefile                 common commands (make help)
```

## Run locally

Requirements: Python 3.13, [uv](https://docs.astral.sh/uv/), PostgreSQL 16+ with the `pgvector` extension
(`make db` starts one in Docker), Node 22 and pnpm for the web apps. With those in place, `make db setup` then
`make api`, `make desk` and `make student` in separate terminals. The steps by hand:

```bash
cd backend
uv sync
createdb concierge
export CONCIERGE_DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/concierge
uv run alembic upgrade head
uv run python -m concierge.seed
uv run uvicorn --factory concierge.main:app --reload
```

API docs: http://localhost:8000/api/v1/concierge/docs

### Try it without a phone

The developer simulator posts correctly signed provider webhooks and shows what the fake provider "delivered":

```bash
API=http://localhost:8000/api/v1/concierge
# A new WhatsApp number says hi and asks for its balance; the bot starts identity verification
curl -s $API/dev/simulator/send -H 'content-type: application/json' -d '{"from_e164":"+27820000001","text":"What is my fee balance"}'
curl -s $API/dev/simulator/send -H 'content-type: application/json' -d '{"from_e164":"+27820000001","text":"20230001"}'
curl -s $API/dev/simulator/send -H 'content-type: application/json' -d '{"from_e164":"+27820000001","text":"2004/03/21"}'
# The code goes by SMS to the number registered in the student record
curl -s "$API/dev/simulator/otp?e164=%2B27710000001"
curl -s $API/dev/simulator/send -H 'content-type: application/json' -d '{"from_e164":"+27820000001","text":"<code>"}'
curl -s "$API/dev/simulator/inbox?e164=%2B27820000001"
```

Staff tokens for the API: `POST $API/dev/login {"username": "agent.thandi"}` (also `supervisor.lindiwe`, `km.ruth`,
`editor.sizwe`, `admin.kevin`). Student token: `{"student_number": "20230001"}`. These developer routes exist only
when `CONCIERGE_ENV` is `local` or `test`.

## Service desk

With the API running on port 8000:

```bash
cd web/desk
pnpm install
pnpm dev            # http://localhost:5173, proxies /api to CONCIERGE_API (default http://localhost:8000)
```

Sign in as a seeded staff member on the local sign-in page (in deployed environments this is Keycloak with MFA).
Use the **Phone simulator** page to message the bot as a student over WhatsApp or SMS and watch tickets arrive
in the inbox. Live updates use server-sent events from `/desk/stream`.

- Inbox: views and queues with counts and SLA risk, Accept next, sorted by SLA due time, preview pane.
- Ticket workspace: full cross-channel transcript with the bot summary, Reply and Internal note, WhatsApp
  24-hour window banner with approved-template picker, canned replies, soft lock while typing, resolve with a
  resolution code, optimistic concurrency (If-Match, reload on conflict), student context on demand (MFA and
  audited), knowledge search with insert and cite, history and related tickets.
- Wallboard and routing simulator for supervisors.
- Appointments (appointment officers): one day at a time, walk-up check-in by code or QR, start, complete and
  no-show.
- Documents (document officers): review queue by state, evidence opened through an audited link, approve, reject
  with a reason code, revoke.
- Broadcasts (communications officers): segment builder with a live, anonymised preview count, template and
  channels, submit, a second officer approves, delivery stats by channel. Supervisors can send emergency
  broadcasts (two approvers).
- Surveys: results with small groups hidden, ad hoc surveys, low-rating follow-ups for supervisors.

The navigation shows only the pages a role may use. Seeded officer logins: `appointments.nosipho`,
`documents.faith`, `comms.anele`, `comms.jacques`, `supervisor.lindiwe`.

`pnpm typecheck` and `pnpm build` must pass before a merge.

## Student app

With the API running on port 8000:

```bash
cd web/student
pnpm install
pnpm dev            # http://localhost:5174
```

Sign in with the demo student 20230004, date of birth 2003/04/10 (registered, so every document type is open), or
20230001 (registration pending, which shows the eligibility messages). The one-time code goes to the fake SMS
provider; in development the sign-in page has a **Show the code** link that reads it from the simulator.

- Home shows each status card with its source and "as at" time; the detail pages work from the cache when offline.
- Chat is the same bot and handover as WhatsApp, with one history across channels, citations and quick replies.
- Requests can be written offline: they are encrypted (AES-GCM, key not extractable) in IndexedDB and sent when
  the connection returns. Signing out wipes the offline data and caches.
- Bookings: choose a service and slot, then a QR check-in pass (cached for offline use); reschedule and cancel
  respect the cut-off.
- Documents: eligibility shown before requesting, evidence upload (scanned), payment reference, download, and a
  public `/verify/<code>` page for employers.
- Notices with topic muting, pending surveys, and Profile for language, channel, quiet hours, consents per purpose
  and channel, and linked numbers.
- English and isiZulu interface text.
- It is a full web application as well as a phone app: from 1024 px wide it shows a sidebar with every section,
  wider pages (home dashboard with notices and open requests, two-column timetable, bookings and documents) and a
  two-panel sign-in page. Below that it keeps the bottom tab bar.

`pnpm build` produces the service worker and the web manifest.

## Design

Both apps share one design system in Tailwind 4 `@theme` tokens (`src/index.css`): Lexend for headings and
Source Sans 3 for text, self-hosted through Fontsource so nothing loads from a third-party CDN (POPIA) and the
student app works offline. The student app is teal (`#0f766e`), the staff desk navy (`#1e3a5f`). Cards use soft
layered shadows, buttons press in slightly, every control has a visible focus ring, and motion is switched off
for users who ask for reduced motion. The rules come from the taste-skill and ui-ux-pro-max design guides.

## Tests

```bash
cd backend
createdb concierge_test   # recreated and migrated by the test run
uv run pytest
```

## Status

| Slice | State |
|---|---|
| 1. Schema and migrations (61 tables, RLS, audit chain, outbox) | done |
| 2. Core domain and API (identity, consent, conversation engine, knowledge/RAG, self-service, ticketing, SLA) | done, 46 tests passing |
| 3. Staff service desk UI | done (typecheck, build and a browser smoke run pass) |
| 4a. Appointments, document requests, broadcasts and notices, surveys | done, 65 tests passing |
| 4c. Staff screens for appointments, documents, broadcasts, surveys; desktop web layout; design pass | done (desktop and phone browser walk-throughs pass) |
| 4b. Student PWA | done (typecheck, build and a browser walk-through including offline replay pass) |

Defaults chosen where the specification leaves a value open are marked `ASSUMED` in code and listed in
`docs/decisions.md`.
