"""Appointments, documents, broadcasts, notices and surveys through the HTTP API (FR-CC-AP, DR, NT, SV).

Tokens are issued before the clock is frozen: token checks use real time, business rules use the app clock.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from concierge.container import deps
from concierge.integrations.messaging import FakeMessagingProvider
from concierge.seed import sid
from concierge.shared import clock
from concierge.shared.clock import SAST
from concierge.shared.db import DbContext
from concierge.shared.models import JobLedger, SurveyResponse
from tests.conftest import API, drain, login
from tests.integration.test_journeys import Phone, link

MONDAY = dt.date(2027, 3, 1)
CTL = sid("campus", "CTL")
FINAID = sid("service", "finaid")
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
)


def at(h: int, m: int = 0, day: dt.date = MONDAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(h, m), SAST)


@pytest.fixture
def frozen() -> Iterator[Any]:
    yield clock.freeze
    clock.freeze(None)


def starts(item: dict[str, Any]) -> dt.datetime:
    return dt.datetime.fromisoformat(item["starts_at"]).astimezone(SAST)


def body(r: httpx.Response) -> Any:
    assert r.status_code < 400, r.text
    return r.json()


async def run_job(client: httpx.AsyncClient, name: str) -> Any:
    return body(await client.post(f"{API}/dev/jobs/run", params={"name": name}))


async def test_appointments_book_race_cutoff_reschedule_checkin_and_survey(client: httpx.AsyncClient, frozen: Any) -> None:
    a = await login(client, student_number="20230002")
    b = await login(client, student_number="20230003")
    officer = await login(client, username="appointments.nosipho")
    sup = await login(client, username="supervisor.lindiwe")
    frozen(at(7))

    services = body(await client.get(f"{API}/services", headers=a, params={"campus_id": str(CTL)}))["items"]
    assert {s["name"] for s in services} >= {"Financial aid interview", "Counselling session", "Registration help"}
    slots = body(
        await client.get(
            f"{API}/services/{FINAID}/slots", headers=a, params={"from": MONDAY.isoformat(), "to": MONDAY.isoformat()}
        )
    )["items"]
    first = slots[0]
    assert dt.datetime.fromisoformat(first["starts_at"]) == at(9)

    # FR-CC-AP-03: two students race for the last place; exactly one wins.
    ra, rb = await asyncio.gather(
        client.post(f"{API}/me/appointments", headers=a, json={"slot": first["slot"]}),
        client.post(f"{API}/me/appointments", headers=b, json={"slot": first["slot"]}),
    )
    assert sorted([ra.status_code, rb.status_code]) == [201, 409]
    loser = rb if rb.status_code == 409 else ra
    assert loser.json()["code"] == "SLOT_UNAVAILABLE"
    winner_headers = a if ra.status_code == 201 else b
    appt = (ra if ra.status_code == 201 else rb).json()
    assert appt["status"] == "booked" and len(appt["checkin_code"]) == 6
    after = body(
        await client.get(
            f"{API}/services/{FINAID}/slots", headers=a, params={"from": MONDAY.isoformat(), "to": MONDAY.isoformat()}
        )
    )["items"]
    assert first["slot"] not in {s["slot"] for s in after}

    # Cut-off: 2 hours before a 4-hour cut-off is too late to cancel.
    r = await client.patch(f"{API}/me/appointments/{appt['id']}", headers=winner_headers, json={"action": "cancel"})
    assert r.status_code == 409 and r.json()["code"] == "STATE_CONFLICT"

    # Reschedule a Tuesday booking to Wednesday: one booking remains, at the new time.
    other = b if winner_headers is a else a
    tue = body(
        await client.get(f"{API}/services/{FINAID}/slots", headers=other, params={"from": "2027-03-02", "to": "2027-03-03"})
    )["items"]
    tue_slot = next(s for s in tue if starts(s) == at(9, 50, dt.date(2027, 3, 2)))
    wed_slot = next(s for s in tue if starts(s) == at(9, 0, dt.date(2027, 3, 3)))
    booked = body(await client.post(f"{API}/me/appointments", headers=other, json={"slot": tue_slot["slot"]}))
    moved = body(
        await client.patch(
            f"{API}/me/appointments/{booked['id']}", headers=other, json={"action": "reschedule", "slot": wed_slot["slot"]}
        )
    )
    assert starts(moved) == at(9, 0, dt.date(2027, 3, 3)) and moved["id"] != booked["id"]
    upcoming = body(await client.get(f"{API}/me/appointments", headers=other))["items"]
    assert [x["id"] for x in upcoming if x["service"] == "Financial aid interview"] == [moved["id"]]

    # Check-in opens 30 minutes before (FR-CC-AP-04).
    r = await client.post(f"{API}/appointments/checkin", headers=winner_headers, json={"code": appt["checkin_code"]})
    assert r.status_code == 409
    frozen(at(8, 45))
    ci = body(await client.post(f"{API}/appointments/checkin", headers=winner_headers, json={"code": appt["checkin_code"]}))
    assert ci["status"] == "checked_in" and ci["position"] == 1

    # Staff complete it; the student gets one survey for this case (FR-CC-SV-01) and a 1/5 creates a follow-up.
    frozen(at(9, 20))
    body(await client.patch(f"{API}/appointments/{appt['id']}", headers=officer, json={"status": "completed"}))
    pending = body(await client.get(f"{API}/me/surveys/pending", headers=winner_headers))["items"]
    inv = next(p for p in pending if p.get("case_id") == appt["id"])
    scale = next(q for q in inv["questions"] if q["kind"] == "scale")
    r = await client.post(
        f"{API}/me/surveys/{inv['id']}/responses",
        headers=winner_headers,
        json={"invite_id": inv["invite_id"], "answers": {scale["id"]: 1}},
    )
    assert r.status_code == 201, r.text
    again = await client.post(
        f"{API}/me/surveys/{inv['id']}/responses",
        headers=winner_headers,
        json={"invite_id": inv["invite_id"], "answers": {scale["id"]: 5}},
    )
    assert again.status_code == 409
    tasks = body(await client.get(f"{API}/followups", headers=sup))["items"]
    assert any(t["kind"] == "low_rating" and "appointment" in t["note"] for t in tasks)


async def test_no_show_policy_and_reminders(client: httpx.AsyncClient, frozen: Any) -> None:
    c = await login(client, student_number="20230005")
    officer = await login(client, username="appointments.nosipho")
    sup = await login(client, username="supervisor.lindiwe")
    day = dt.date(2027, 3, 8)
    frozen(at(6, day=day) - dt.timedelta(days=1))
    ids = []
    for key, hhmm in (("finaid", "09:25"), ("counselling", "10:00"), ("reghelp", "11:00")):
        items = body(
            await client.get(
                f"{API}/services/{sid('service', key)}/slots", headers=c, params={"from": day.isoformat(), "to": day.isoformat()}
            )
        )["items"]
        h, m = map(int, hhmm.split(":"))
        s = next(x for x in items if starts(x) == at(h, m, day))
        ids.append(body(await client.post(f"{API}/me/appointments", headers=c, json={"slot": s["slot"]}))["id"])

    # Reminders: 24 hours before goes once; 2 hours before goes once.
    fake = deps().messaging
    assert isinstance(fake, FakeMessagingProvider)
    frozen(at(9, day=day) - dt.timedelta(hours=23))
    assert (await run_job(client, "appointment_reminders")) == {"ran": "appointment_reminders"}
    frozen(at(9, day=day) - dt.timedelta(hours=22))
    await run_job(client, "appointment_reminders")
    async with deps().db.unit_of_work(DbContext.system()) as s:
        n24 = await s.scalar(
            select(func.count()).where(JobLedger.job == "appointment_reminders", JobLedger.key.in_([f"{i}:24h" for i in ids]))
        )
    assert n24 == 3

    frozen(at(12, day=day))
    for i in ids[:2]:
        body(await client.patch(f"{API}/appointments/{i}", headers=officer, json={"status": "no_show"}))
    tasks_before = [t for t in body(await client.get(f"{API}/followups", headers=sup))["items"] if t["kind"] == "no_show_policy"]
    body(await client.patch(f"{API}/appointments/{ids[2]}", headers=officer, json={"status": "no_show"}))
    tasks = [t for t in body(await client.get(f"{API}/followups", headers=sup))["items"] if t["kind"] == "no_show_policy"]
    assert len(tasks) == len(tasks_before) + 1
    # A no-show before the start time is refused.
    r = await client.patch(f"{API}/appointments/{ids[0]}", headers=officer, json={"status": "completed"})
    assert r.status_code == 409


async def test_documents_auto_manual_fee_verify_and_revoke(client: httpx.AsyncClient) -> None:
    st = await login(client, student_number="20230004")
    pending_student = await login(client, student_number="20230001")
    officer = await login(client, username="documents.faith")
    types = {t["code"]: t for t in body(await client.get(f"{API}/document-types", headers=st))["items"]}
    assert types["proof_of_registration"]["eligible"] and types["proof_of_registration"]["instant"]

    # Not eligible: registration is not complete.
    r = await client.post(
        f"{API}/me/document-requests", headers=pending_student, json={"document_type_id": types["proof_of_registration"]["id"]}
    )
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "NOT_ELIGIBLE"

    # Auto-fulfilment: the PDF is generated, delivered and verifiable (FR-CC-DR-03, DR-06).
    req = body(
        await client.post(
            f"{API}/me/document-requests",
            headers=st,
            json={"document_type_id": types["proof_of_registration"]["id"], "purpose": "Bank account"},
        )
    )
    assert req["status"] in ("fulfilling", "issued")
    await drain()
    mine = {x["id"]: x for x in body(await client.get(f"{API}/me/document-requests", headers=st))["items"]}
    issued = mine[req["id"]]
    assert issued["status"] == "issued" and issued["download"]
    pdf = await client.get(f"{API}/me/document-requests/{req['id']}/download", headers=st)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    v = body(await client.get(f"{API}/public/documents/verify/{issued['verification_code']}"))
    assert v["valid"] and v["sha256"] == hashlib.sha256(pdf.content).hexdigest()
    assert set(v) == {"valid", "status", "document_type", "issued_on", "document_id", "sha256"}  # no personal data
    assert (await client.get(f"{API}/public/documents/verify/AAAA-BBBB-CCCC")).status_code == 404

    # Other students cannot download it.
    other = await login(client, student_number="20230007")
    assert (await client.get(f"{API}/me/document-requests/{req['id']}/download", headers=other)).status_code == 404

    # Revocation shows on the public page.
    body(await client.post(f"{API}/document-requests/{req['id']}/revoke", headers=officer, json={"reason": "Issued in error"}))
    v = body(await client.get(f"{API}/public/documents/verify/{issued['verification_code']}"))
    assert not v["valid"] and v["status"] == "revoked"

    # Manual review with evidence and a fee released by the finance event (FR-CC-DR-04, DR-05).
    rec = types["academic_record"]
    r = await client.post(f"{API}/me/document-requests", headers=st, json={"document_type_id": rec["id"]})
    assert r.status_code == 422  # evidence required
    bad = await client.post(f"{API}/me/files", headers=st, files={"file": ("x.png", b"MZ\x90\x00not an image", "image/png")})
    assert bad.status_code == 422
    up = body(await client.post(f"{API}/me/files", headers=st, files={"file": ("id.png", PNG, "image/png")}))
    req2 = body(
        await client.post(
            f"{API}/me/document-requests", headers=st, json={"document_type_id": rec["id"], "evidence_file_ids": [up["id"]]}
        )
    )
    assert req2["status"] == "in_review"
    work = body(await client.get(f"{API}/document-requests", headers=officer))["items"]
    assert any(w["id"] == req2["id"] and w["evidence_file_ids"] == [up["id"]] for w in work)
    ev = await client.get(f"{API}/document-requests/{req2['id']}/evidence/{up['id']}", headers=officer)
    assert ev.status_code == 200 and ev.content == PNG
    assert (await client.get(f"{API}/document-requests", headers=st)).status_code == 403
    approved = body(
        await client.post(f"{API}/document-requests/{req2['id']}/decision", headers=officer, json={"decision": "approve"})
    )
    assert approved["status"] == "awaiting_payment" and approved["payment_ref"]
    assert not body(
        await client.post(f"{API}/dev/finance/payment", json={"reference": approved["payment_ref"], "amount": "20.00"})
    )["released"]
    assert body(await client.post(f"{API}/dev/finance/payment", json={"reference": approved["payment_ref"], "amount": "50.00"}))[
        "released"
    ]
    mine = {x["id"]: x for x in body(await client.get(f"{API}/me/document-requests", headers=st))["items"]}
    assert mine[req2["id"]]["status"] == "issued"

    # Rejection needs a reason code and a message.
    letter = types["employer_letter"]
    req3 = body(await client.post(f"{API}/me/document-requests", headers=st, json={"document_type_id": letter["id"]}))
    r = await client.post(f"{API}/document-requests/{req3['id']}/decision", headers=officer, json={"decision": "reject"})
    assert r.status_code == 422
    rej = body(
        await client.post(
            f"{API}/document-requests/{req3['id']}/decision",
            headers=officer,
            json={"decision": "reject", "code": "evidence_missing", "message": "Please attach the employer's request letter."},
        )
    )
    assert rej["status"] == "rejected" and rej["decision_reason"].startswith("Please attach")


async def test_broadcast_segment_four_eyes_send_and_notice_feed(client: httpx.AsyncClient, frozen: Any) -> None:
    anele = await login(client, username="comms.anele")
    jacques = await login(client, username="comms.jacques")
    agent = await login(client, username="agent.thandi")
    ctl_student = await login(client, student_number="20230010")
    rvr_student = await login(client, student_number="20230003")

    definition = {"campus_ids": [str(CTL)]}
    pv = body(await client.post(f"{API}/segments/preview", headers=anele, json={"definition": definition}))
    assert pv["count"] == 7 and len(pv["sample"]) == 5
    assert all(
        set(row) == {"campus", "programme", "level", "study_year", "funding_type", "language", "registration"}
        for row in pv["sample"]
    )
    assert (await client.post(f"{API}/segments/preview", headers=agent, json={"definition": definition})).status_code == 403
    opts = body(await client.get(f"{API}/segments/options", headers=anele))
    assert str(CTL) in {c["id"] for c in opts["campuses"]} and opts["programmes"]
    assert "registered" in opts["registration_statuses"]
    assert (await client.get(f"{API}/segments/options", headers=agent)).status_code == 403
    seg = body(await client.post(f"{API}/segments", headers=anele, json={"name": "Central campus", "definition": definition}))

    b = body(
        await client.post(
            f"{API}/broadcasts",
            headers=anele,
            json={
                "title": "Library hours",
                "segment_id": seg["id"],
                "template_code": "notice_general",
                "topic": "campus",
                "template_params": {"title": "Library", "body": "The library opens at 07:00 during exams."},
            },
        )
    )
    assert b["status"] == "draft"
    body(await client.post(f"{API}/broadcasts/{b['id']}/submit", headers=anele))
    own = await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=anele)
    assert own.status_code == 403  # FR-CC-NT-01: the approver is not the creator
    assert body(await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=jacques))["status"] == "scheduled"

    for _ in range(5):
        await run_job(client, "broadcast_dispatch")
    await drain()
    st = body(await client.get(f"{API}/broadcasts/{b['id']}/stats", headers=anele))
    assert st["status"] == "sent" and st["recipients"] == 7 and st["processed"] == 7
    assert st["sent"] + st["opted_out"] + st["failed"] == 7
    # Students without a verified number still get the in-app notice, so they count as sent by app, not failed.
    assert st["failed"] == 0 and st["by_channel"].get("app", 0) >= 1, st

    feed = body(await client.get(f"{API}/me/notices", headers=ctl_student))["items"]
    notice = next(n for n in feed if n["title"] == "Library hours")
    assert not notice["read"]
    body(await client.post(f"{API}/me/notices/{notice['id']}", headers=ctl_student, json={"action": "read"}))
    feed = body(await client.get(f"{API}/me/notices", headers=ctl_student))["items"]
    assert next(n for n in feed if n["id"] == notice["id"])["read"]
    assert all(n["title"] != "Library hours" for n in body(await client.get(f"{API}/me/notices", headers=rvr_student))["items"])


async def test_emergency_needs_two_approvers_and_bypasses_quiet_hours(client: httpx.AsyncClient, frozen: Any) -> None:
    phone = Phone(client, "+27710000013")
    await link(client, phone, "20230013", "2005/01/10")
    sup = await login(client, username="supervisor.lindiwe")
    anele = await login(client, username="comms.anele")
    jacques = await login(client, username="comms.jacques")
    seg = body(
        await client.post(
            f"{API}/segments", headers=anele, json={"name": "Central emergency", "definition": {"campus_ids": [str(CTL)]}}
        )
    )
    # Supervisors compose emergencies, so they may list and preview segments too.
    assert seg["id"] in {x["id"] for x in body(await client.get(f"{API}/segments", headers=sup))["items"]}
    assert (
        body(await client.post(f"{API}/segments/preview", headers=sup, json={"definition": {"campus_ids": [str(CTL)]}}))["count"]
        == 7
    )
    r = await client.post(
        f"{API}/broadcasts",
        headers=anele,
        json={
            "title": "Closure",
            "segment_id": seg["id"],
            "template_code": "emergency_notice",
            "purpose": "emergency",
            "template_params": {"body": "x"},
        },
    )
    assert r.status_code == 403  # only supervisors start emergency broadcasts
    b = body(
        await client.post(
            f"{API}/broadcasts",
            headers=sup,
            json={
                "title": "Campus closed",
                "segment_id": seg["id"],
                "template_code": "emergency_notice",
                "purpose": "emergency",
                "topic": "campus",
                "template_params": {"body": "Central Campus is closed tomorrow because of flooding."},
            },
        )
    )
    body(await client.post(f"{API}/broadcasts/{b['id']}/submit", headers=sup))
    assert (await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=sup)).status_code == 403
    first = body(await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=anele))
    assert first["status"] == "pending_approval"  # one approval is not enough (FR-CC-NT-04)
    assert (await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=anele)).status_code == 403
    frozen(dt.datetime.now(SAST).replace(hour=22, minute=0))  # inside quiet hours
    assert body(await client.post(f"{API}/broadcasts/{b['id']}/approve", headers=jacques))["status"] == "scheduled"
    phone.new()
    for _ in range(3):
        await run_job(client, "broadcast_dispatch")
    await drain()
    got = Phone.text(phone.new())
    assert "URGENT" in got and "flooding" in got  # delivered at 22:00, not held until 07:00


async def test_adhoc_survey_for_a_segment_is_anonymous(client: httpx.AsyncClient) -> None:
    anele = await login(client, username="comms.anele")
    st = await login(client, student_number="20230016")
    outside = await login(client, student_number="20230002")
    seg = body(
        await client.post(
            f"{API}/segments", headers=anele, json={"name": "Central survey", "definition": {"campus_ids": [str(CTL)]}}
        )
    )
    sv = body(
        await client.post(
            f"{API}/surveys",
            headers=anele,
            json={
                "title": "Library survey",
                "segment_id": seg["id"],
                "questions": [
                    {"kind": "scale", "prompt": "How useful is the library?"},
                    {"kind": "single", "prompt": "When do you visit?", "options": {"choices": ["Morning", "Afternoon"]}},
                    {"kind": "text", "prompt": "Anything else?", "required": False},
                ],
            },
        )
    )
    body(await client.post(f"{API}/surveys/{sv['id']}/status", headers=anele, json={"status": "open"}))
    pend = body(await client.get(f"{API}/me/surveys/pending", headers=st))["items"]
    s = next(p for p in pend if p["id"] == sv["id"])
    assert "anonymous" in s["notice"]
    assert all(p["id"] != sv["id"] for p in body(await client.get(f"{API}/me/surveys/pending", headers=outside))["items"])
    q = {x["kind"]: x["id"] for x in s["questions"]}
    bad = await client.post(f"{API}/me/surveys/{sv['id']}/responses", headers=st, json={"answers": {q["scale"]: 9}})
    assert bad.status_code == 422
    ok = await client.post(
        f"{API}/me/surveys/{sv['id']}/responses", headers=st, json={"answers": {q["scale"]: 4, q["single"]: "Morning"}}
    )
    assert ok.status_code == 201, ok.text
    dup = await client.post(
        f"{API}/me/surveys/{sv['id']}/responses", headers=st, json={"answers": {q["scale"]: 4, q["single"]: "Morning"}}
    )
    assert dup.status_code == 409
    res = body(await client.get(f"{API}/surveys/{sv['id']}/results", headers=anele))
    assert res["responses"] == 1
    assert res["questions"][0]["groups"] == [{"group": None, "suppressed_groups": 1, "note": "Groups under 5 are hidden"}]
    async with deps().db.unit_of_work(DbContext.system()) as sess:
        row = (await sess.execute(select(SurveyResponse).where(SurveyResponse.survey_id == sv["id"]))).scalar_one()
        assert row.student_id is None  # anonymous survey: no student id on the response
