# Decisions where the specification leaves a value open

Each value below is marked `ASSUMED` in code. Business values live in `backend/src/concierge/shared/params.py`
and can be changed at run time through the parameters table, without a release.

| Area | Value chosen | Where |
|---|---|---|
| SLA, low priority first response | 8 business hours ("1 working day") | `shared/params.py` |
| SLA resolution targets (not given) | urgent 1 day, high 2, normal 3, low 5 business days | `shared/params.py` |
| AI monthly token budget ("set at kickoff") | 2,000,000 tokens | `shared/params.py` |
| Welfare on-call contact | Placeholder number 0800 000 000; **must be replaced** before go-live | `shared/params.py` |
| Average handle time for wait estimates | 6 minutes | `modules/ticketing/service.py` |
| Knowledge review grace period | 14 days, matching the "overdue > 14 days" measure | `modules/knowledge/service.py` |
| isiZulu wording and safety phrases | First draft; needs review by a bilingual editor | `modules/conversation/texts.py`, `modules/nlu/safety.py` |
| Appointment check-in window | Opens 30 minutes before the start, closes 15 minutes after | `modules/appointments/domain.py` |
| No-show policy window ("a term") | Last six months (183 days) | `modules/appointments/domain.py` |
| Emergency broadcast approvers | Two distinct approvers, each a supervisor or communications officer, neither the creator | `shared/authz.py` |
| Public document verification rate limit | 30 lookups per hour per IP address | `api/documents.py` |
| Topics a student can mute | general, fees, funding, exams, registration, events | `web/student/src/pages/More.tsx` |
| Offline outbox lifetime | Queued writes expire after 7 days on the device | `web/student/src/lib/offline.ts` |
| Money in SMS and WhatsApp text | Ordinary spaces ("R 1 234,56"), not non-breaking ones, so SMS stays in the cheaper GSM-7 character set | `modules/conversation/texts.py` |
| Broadcast recipient with no verified phone number | Counted as delivered in the app when the broadcast plan includes the app; failed only when no channel can reach them | `modules/broadcast/service.py` |
| Delayed jobs in local runs | The inline job runner does not wait for delayed jobs (for example quiet hours) when draining; deployed Celery uses countdowns | `shared/jobs.py` |
| Who may see broadcast segment options and previews | Communications officers and supervisors | `shared/authz.py` |
| Visual design | Lexend and Source Sans 3, teal student app, navy staff desk, no external font CDN | `web/*/src/index.css` |
