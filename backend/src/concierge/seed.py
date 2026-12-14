"""Synthetic seed data for local development and tests: `python -m concierge.seed`.

Every row uses a fixed id (uuid5 of a natural key), so running the seed twice changes nothing. No real person's
data is used: names, numbers and dates of birth are invented. The demo student for walkthroughs is
student number 20230001, date of birth 2004/03/21, registered mobile +27710000001.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from concierge import container
from concierge.settings import get_settings
from concierge.shared import clock
from concierge.shared.auth import Principal
from concierge.shared.core_models import Campus, NotificationTemplate, Programme, Staff, Student
from concierge.shared.db import DbContext
from concierge.shared.models import (
    Article,
    BusinessCalendar,
    CalendarException,
    CannedResponse,
    ConsentText,
    DocumentType,
    Queue,
    QueueMember,
    RoutingRule,
    Service,
    ServiceRoster,
    SlaPolicy,
)

NS = uuid.UUID("6b1c9a52-3f5e-4c1d-9a0e-2b7d4e8f1a30")


def sid(*parts: str) -> uuid.UUID:
    return uuid.uuid5(NS, "/".join(parts))


CAMPUSES = [("CTL", "Central Campus"), ("NTH", "Northside Campus"), ("RVR", "Riverside Campus")]
PROGRAMMES = [
    ("NCV-IT", "NC(V) Information Technology and Computer Science", "NC(V) L3"),
    ("N6-BM", "N6 Business Management", "N6"),
    ("NCV-ENG", "NC(V) Engineering and Related Design", "NC(V) L2"),
    ("N4-HR", "N4 Human Resource Management", "N4"),
    ("OCC-ELEC", "Occupational Certificate: Electrician", "OC L4"),
]
FIRST = [
    "Thabo",
    "Lerato",
    "Sipho",
    "Nomvula",
    "Ayanda",
    "Kagiso",
    "Zanele",
    "Bongani",
    "Precious",
    "Lwazi",
    "Naledi",
    "Mpho",
    "Siyabonga",
    "Palesa",
    "Andile",
    "Refilwe",
    "Themba",
    "Busisiwe",
    "Karabo",
    "Nandi",
]
LAST = ["Dlamini", "Mokoena", "Nkosi", "Khumalo", "Mahlangu", "Molefe", "Zulu", "Ndlovu", "Sithole", "Mabaso"]
STAFF = [
    ("agent.thandi", "Thandi Mthembu", ["agent"], ["en", "zu"]),
    ("agent.pieter", "Pieter van Wyk", ["agent"], ["en", "af"]),
    ("agent.zodwa", "Zodwa Ngcobo", ["agent"], ["zu", "en"]),
    ("supervisor.lindiwe", "Lindiwe Shabalala", ["supervisor", "agent"], ["en", "zu"]),
    ("km.ruth", "Ruth Pillay", ["knowledge_manager"], ["en"]),
    ("editor.sizwe", "Sizwe Cele", ["content_editor"], ["en", "zu"]),
    ("comms.anele", "Anele Mkhize", ["communications_officer"], ["en", "zu"]),
    ("comms.jacques", "Jacques Botha", ["communications_officer"], ["en", "af"]),
    ("appointments.nosipho", "Nosipho Dube", ["appointment_officer"], ["en", "zu"]),
    ("documents.faith", "Faith Maluleke", ["document_officer"], ["en"]),
    ("admin.kevin", "Kevin Naidoo", ["administrator"], ["en"]),
    ("privacy.grace", "Grace Moloi", ["information_officer"], ["en"]),
    ("analyst.oupa", "Oupa Masilela", ["analyst"], ["en"]),
]
QUEUES = [  # name, languages, members
    ("Fees and Funding", ["en", "zu"], ["agent.thandi", "agent.pieter", "supervisor.lindiwe"]),
    ("Registration and Academic", ["en", "zu", "af"], ["agent.pieter", "agent.zodwa", "supervisor.lindiwe"]),
    ("Student Wellbeing", ["en", "zu"], ["agent.zodwa", "agent.thandi", "supervisor.lindiwe"]),
    ("General Enquiries", ["en", "zu", "af"], ["agent.thandi", "agent.pieter", "agent.zodwa", "supervisor.lindiwe"]),
    ("Supervisors", ["en", "zu"], ["supervisor.lindiwe"]),
]
SKILLS = {
    "Fees and Funding": ["fees", "funding", "stipends"],
    "Registration and Academic": ["registration", "results", "timetable", "documents"],
    "Student Wellbeing": ["wellbeing", "*"],
    "General Enquiries": ["*"],
    "Supervisors": ["*"],
}
RULES = [  # order, conditions, queue
    (10, {"welfare": True}, "Student Wellbeing"),
    (20, {"category": ["wellbeing"]}, "Student Wellbeing"),
    (30, {"category": ["fees", "funding", "stipends"]}, "Fees and Funding"),
    (40, {"category": ["registration", "results", "timetable", "documents"]}, "Registration and Academic"),
    (50, {"category": ["complaints"], "priority": ["high", "urgent"]}, "Supervisors"),
    (1000, {}, "General Enquiries"),
]
HOLIDAYS = {
    dt.date(2026, 1, 1): "New Year's Day",
    dt.date(2026, 3, 21): "Human Rights Day",
    dt.date(2026, 4, 3): "Good Friday",
    dt.date(2026, 4, 6): "Family Day",
    dt.date(2026, 4, 27): "Freedom Day",
    dt.date(2026, 5, 1): "Workers' Day",
    dt.date(2026, 6, 16): "Youth Day",
    dt.date(2026, 8, 10): "National Women's Day (observed)",
    dt.date(2026, 9, 24): "Heritage Day",
    dt.date(2026, 12, 16): "Day of Reconciliation",
    dt.date(2026, 12, 25): "Christmas Day",
    dt.date(2026, 12, 26): "Day of Goodwill",
    dt.date(2027, 1, 1): "New Year's Day",
    dt.date(2027, 3, 22): "Human Rights Day (observed)",
    dt.date(2027, 3, 26): "Good Friday",
    dt.date(2027, 3, 29): "Family Day",
    dt.date(2027, 4, 27): "Freedom Day",
    dt.date(2027, 6, 16): "Youth Day",
    dt.date(2027, 8, 9): "National Women's Day",
    dt.date(2027, 9, 24): "Heritage Day",
    dt.date(2027, 12, 16): "Day of Reconciliation",
    dt.date(2027, 12, 27): "Day of Goodwill (observed)",
}
WEEKLY = {
    "mon": [["08:00", "16:30"]],
    "tue": [["08:00", "16:30"]],
    "wed": [["08:00", "16:30"]],
    "thu": [["08:00", "16:30"]],
    "fri": [["08:00", "15:30"]],
    "sat": [],
    "sun": [],
}
TEMPLATES = [  # code, category, params, en, zu
    (
        "ticket_reply",
        "service",
        ["ref"],
        "There is a new reply on your request {{ ref }}. Open the student app or reply here to read it.",
        "Kukhona impendulo entsha esicelweni sakho {{ ref }}. Vula i-app yomfundi noma uphendule lapha ukuze uyifunde.",
    ),
    (
        "ticket_delay",
        "service",
        ["ref"],
        "Your request {{ ref }} is taking longer than planned. A supervisor is following it up.",
        "Isicelo sakho {{ ref }} sithatha isikhathi eside kunokulindelekile. Umphathi uyasilandelela.",
    ),
    (
        "ticket_waiting_for_you",
        "service",
        ["ref"],
        "We are waiting for information from you on request {{ ref }}. Please reply so we can continue.",
        "Silinde imininingwane evela kuwe esicelweni {{ ref }}. Sicela uphendule ukuze siqhubeke.",
    ),
    (
        "ticket_autoresolved",
        "service",
        ["ref"],
        "We closed request {{ ref }} because we did not hear from you. Reply within 7 days to reopen it.",
        "Sivale isicelo {{ ref }} ngoba asizwanga lutho kuwe. Phendula phakathi kwezinsuku ezi-7 ukuze usivule futhi.",
    ),
    (
        "ticket_resolved",
        "service",
        ["ref"],
        "Your request {{ ref }} was resolved. How would you rate the help? Reply 1 (poor) to 5 (excellent).",
        "Isicelo sakho {{ ref }} sixazululiwe. Ungalikala kanjani usizo? Phendula ngo-1 (kubi) kuya ku-5 (kuhle kakhulu).",
    ),
    (
        "appointment_reminder",
        "service",
        ["service", "when", "venue"],
        "Reminder: {{ service }} on {{ when }} at {{ venue }}.",
        "Isikhumbuzo: {{ service }} ngo-{{ when }} e-{{ venue }}.",
    ),
    (
        "appointment_booked",
        "service",
        ["service", "when", "venue", "code"],
        "Booked: {{ service }} on {{ when }} at {{ venue }}. Your check-in code is {{ code }}.",
        "Kubhukhiwe: {{ service }} ngo-{{ when }} e-{{ venue }}. Ikhodi yakho yokungena ithi {{ code }}.",
    ),
    (
        "appointment_cancelled",
        "service",
        ["service", "when"],
        "Your {{ service }} appointment on {{ when }} is cancelled.",
        "Isikhathi sakho se-{{ service }} ngo-{{ when }} sikhanseliwe.",
    ),
    (
        "appointment_no_show_warning",
        "service",
        ["count"],
        "You missed {{ count }} appointments recently. Please cancel in the app if you cannot attend, so others can use the slot.",
        "Uphuthelwe izikhathi ezi-{{ count }} muva nje. Sicela ukhansele ku-app uma ungeke ukwazi ukufika, ukuze abanye basebenzise isikhathi.",
    ),
    (
        "survey_invite",
        "service",
        ["kind"],
        "How did we do? Rate your recent experience in the student app under Surveys. It takes 30 seconds.",
        "Senze kanjani? Linganisa okwenzeke kuwe muva nje ku-app yomfundi ngaphansi kwe-Surveys. Kuthatha imizuzwana engama-30.",
    ),
    (
        "document_status",
        "service",
        ["ref", "document", "status"],
        "Your {{ document }} request {{ ref }} is now: {{ status }}.",
        "Isicelo sakho se-{{ document }} {{ ref }} manje sithi: {{ status }}.",
    ),
    (
        "document_ready",
        "service",
        ["ref", "document"],
        "Your {{ document }} ({{ ref }}) is ready. Download it in the student app under Documents.",
        "I-{{ document }} yakho ({{ ref }}) isilungile. Yilande ku-app yomfundi ngaphansi kwe-Documents.",
    ),
    (
        "notice_general",
        "service",
        ["title", "body"],
        "{{ title }}: {{ body }}",
        "{{ title }}: {{ body }}",
    ),
    (
        "emergency_notice",
        "service",
        ["body"],
        "URGENT from the College: {{ body }}",
        "OKUPHUTHUMAYO okuvela eKolishi: {{ body }}",
    ),
]

SERVICES = [  # key, name, campus, duration, buffer, capacity, venue, what to bring, rosters (staff, weekdays, start, end)
    (
        "finaid",
        "Financial aid interview",
        "CTL",
        20,
        5,
        1,
        "Student Support Office, Block A",
        "Your ID document and any letters from NSFAS.",
        [("appointments.nosipho", (0, 1, 2, 3, 4), "09:00", "12:00"), ("agent.zodwa", (1, 3), "13:00", "15:00")],
    ),
    (
        "counselling",
        "Counselling session",
        "CTL",
        45,
        15,
        1,
        "Wellness Centre, Room 4",
        None,
        [("supervisor.lindiwe", (0, 2, 4), "10:00", "15:00")],
    ),
    (
        "reghelp",
        "Registration help",
        "CTL",
        15,
        0,
        2,
        "Registration Hall",
        "Your ID document and latest results.",
        [("agent.thandi", (0, 1, 2, 3, 4), "08:30", "11:30")],
    ),
]

DOCUMENT_TYPES = [  # code, name, fee, sla hours, auto fulfil, requires approval, evidence, eligibility, description
    (
        "proof_of_registration",
        "Proof of registration",
        "0.00",
        1,
        True,
        False,
        [],
        {"registration_status": ["registered"]},
        "Confirms that you are registered for the current academic year.",
    ),
    (
        "academic_record",
        "Academic record",
        "50.00",
        72,
        False,
        True,
        ["id_document"],
        {"registration_status": ["registered", "deregistered", "completed"]},
        "Your results for all completed subjects.",
    ),
    (
        "employer_letter",
        "Letter for employers",
        "0.00",
        48,
        False,
        True,
        [],
        {"registration_status": ["registered"]},
        "Confirms your studies and expected completion date for an employer.",
    ),
]
ARTICLES = [  # key, title, category, kind, body, zu (title, body) or None
    (
        "registration-dates",
        "When does registration close?",
        "registration",
        "faq",
        "Registration for the 2027 academic year opens on 2027/01/11 and registration closes on 2027/02/05 at 16:00. "
        "Late registration is not possible after the closing date. Bring your ID document, your latest results and proof of address. "
        "You can register online in the student portal or at the registration hall on your campus.",
        (
            "Ukubhalisa kuvala nini?",
            "Ukubhalisa konyaka wezifundo ka-2027 kuvula ngo-2027/01/11 futhi ukubhalisa kuvala ngo-2027/02/05 ngo-16:00. "
            "Ukubhalisa sekwephuzile akunakwenzeka ngemuva kosuku lokuvala. Letha incwadi kamazisi, imiphumela yakho yakamuva nobufakazi bekheli.",
        ),
    ),
    (
        "nsfas-application",
        "How do I apply for NSFAS funding?",
        "funding",
        "guide",
        "Apply for NSFAS funding online at the NSFAS website using your myNSFAS account. Applications for 2027 close on 2027/01/31. "
        "You need a certified copy of your ID, proof of household income and your consent form. "
        "Check your application status in the student app under Funding. Outstanding documents are listed there.",
        (
            "Ngifaka kanjani isicelo soxhaso lwe-NSFAS?",
            "Faka isicelo soxhaso lwe-NSFAS ku-inthanethi kuwebhusayithi ye-NSFAS usebenzisa i-akhawunti yakho ye-myNSFAS. "
            "Izicelo zika-2027 zivala ngo-2027/01/31. Udinga ikhophi eqinisekisiwe kamazisi wakho nobufakazi bemali engenayo yekhaya.",
        ),
    ),
    (
        "fee-payments",
        "How can I pay my fees?",
        "fees",
        "faq",
        "You can pay fees by EFT or at any bank branch into the College account. Always use your student number as the payment reference. "
        "Payments take up to 3 working days to show on your account. Ask the finance office for a payment arrangement if you cannot pay the full amount.",
        None,
    ),
    (
        "exam-rules",
        "What do I need to bring to an exam?",
        "exams",
        "faq",
        "Bring your student card and your ID document to every exam. Arrive at least 30 minutes before the exam starts. "
        "Cell phones are not allowed in the exam venue. If you are sick on the exam day, submit a medical certificate within 3 working days.",
        None,
    ),
    (
        "supplementary-exams",
        "How do supplementary exams work?",
        "exams",
        "faq",
        "Supplementary exams are offered to students who failed a subject with a final mark between 40 and 49 percent. "
        "Apply at the examination office within 5 working days after results are released. The supplementary exam fee is R 150,00 per subject.",
        None,
    ),
    (
        "student-card",
        "I lost my student card. What do I do?",
        "campus",
        "faq",
        "Report a lost student card at the student services office on your campus. A replacement card costs R 50,00 and is ready within 2 working days. "
        "Bring your ID document when you collect the new card.",
        None,
    ),
    (
        "wellness-services",
        "Counselling and wellness support",
        "wellbeing",
        "article",
        "The Student Wellness Centre offers free and confidential counselling. Book an appointment in the student app or walk in during office hours. "
        "If you are in crisis, call the SADAG 24-hour helpline on 0800 567 567 or the emergency number 112.",
        (
            "Ukwelulekwa nokusekelwa kwezempilo",
            "Isikhungo Sezempilo Yabafundi sinikeza ukwelulekwa kwamahhala nokuyimfihlo. Bhuka isikhathi ku-app yomfundi noma ungene ngesikhathi sehhovisi. "
            "Uma usenkingeni, shayela ulayini wosizo we-SADAG ku-0800 567 567 noma inombolo yezimo eziphuthumayo u-112.",
        ),
    ),
    (
        "academic-record",
        "How do I get my academic record or proof of registration?",
        "documents",
        "guide",
        "Request proof of registration or an academic record in the student app under Documents. Proof of registration is issued immediately. "
        "An academic record takes up to 3 working days. Each document has a verification code that employers can check online.",
        None,
    ),
    (
        "timetable-changes",
        "Where do I see timetable changes?",
        "timetable",
        "faq",
        "Timetable changes are shown in the student app under Timetable within 15 minutes of publication. "
        "Changed classes are marked with the new venue or time. Your lecturer also announces changes in class.",
        None,
    ),
    (
        "accommodation",
        "Does the College have student accommodation?",
        "accommodation",
        "article",
        "The College has residences on Central Campus and Riverside Campus. Applications for 2027 open on 2026/10/01. "
        "NSFAS-funded students can apply for an accommodation allowance. Places are limited and allocated by distance from home and academic results.",
        None,
    ),
]
CANNED = [
    (
        "Greeting",
        "Hello {{ student.first_name }}, thank you for contacting the College. I am looking into your request {{ ticket.ref }} now.",
        None,
    ),
    (
        "Need more information",
        "Thank you {{ student.first_name }}. To help you further, please send us a photo or PDF of the document. You can reply here with an attachment.",
        None,
    ),
    (
        "Payment takes 3 days",
        "Payments take up to 3 working days to show on your fee account. If it is not showing after that, please send us your proof of payment.",
        "fees",
    ),
    (
        "NSFAS documents",
        "NSFAS still needs some documents from you. You can see which ones in the student app under Funding. Upload them on the myNSFAS portal.",
        "funding",
    ),
]


async def upsert(s: AsyncSession, model: Any, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        await s.execute(insert(model).values(**r).on_conflict_do_nothing(index_elements=["id"]))


async def seed(s: AsyncSession) -> dict[str, Any]:
    await upsert(s, Campus, [{"id": sid("campus", c), "code": c, "name": n} for c, n in CAMPUSES])
    await upsert(s, Programme, [{"id": sid("programme", c), "code": c, "name": n, "level": lv} for c, n, lv in PROGRAMMES])
    campus_ids = [sid("campus", c) for c, _ in CAMPUSES]
    students = []
    for i in range(20):
        number = f"2023{i + 1:04d}"
        prog = PROGRAMMES[i % len(PROGRAMMES)]
        students.append(
            {
                "id": sid("student", number),
                "student_number": number,
                "first_name": FIRST[i],
                "last_name": LAST[i % len(LAST)],
                "date_of_birth": dt.date(2004, 3, 21) if i == 0 else dt.date(2000 + i % 7, 1 + i % 12, 1 + (i * 3) % 27),
                "mobile_e164": f"+277100000{i + 1:02d}",
                "email": f"student{number}@students.example.org",
                "campus_id": campus_ids[i % 3],
                "programme_id": sid("programme", prog[0]),
                "level": prog[2],
                "study_year": 1 + i % 3,
                "funding_type": ["NSFAS", "NSFAS", "bursary", None][i % 4],
                "registration_status": "registered" if i % 9 else "pending_documents",
                "home_language": "zu" if i % 3 == 1 else "en",
                "tags": ["nsfas"] if i % 4 < 2 else [],
            }
        )
    await upsert(s, Student, students)
    staff_rows = []
    for username, name, roles, langs in STAFF:
        staff_rows.append(
            {
                "id": sid("staff", username),
                "username": username,
                "display_name": name,
                "roles": roles,
                "campus_ids": [],
                "languages": langs,
                "is_active": True,
                "on_call": username == "supervisor.lindiwe",
                "email": f"{username}@college.example.org",
            }
        )
    await upsert(s, Staff, staff_rows)

    cal_id = sid("calendar", "default")
    await upsert(
        s,
        BusinessCalendar,
        [{"id": cal_id, "name": "College office hours", "timezone": "Africa/Johannesburg", "weekly_hours": WEEKLY}],
    )
    await upsert(
        s,
        CalendarException,
        [
            {"id": sid("holiday", d.isoformat()), "calendar_id": cal_id, "on_date": d, "closed": True, "reason": n}
            for d, n in HOLIDAYS.items()
        ],
    )
    sla_id = sid("sla", "default")
    await upsert(
        s,
        SlaPolicy,
        [
            {
                "id": sla_id,
                "name": "Standard (BR-CC-08)",
                "targets": {
                    "urgent": {"first_response_min": 30, "resolution_min": 480},
                    "high": {"first_response_min": 120, "resolution_min": 960},
                    "normal": {"first_response_min": 240, "resolution_min": 1440},
                    "low": {"first_response_min": 480, "resolution_min": 2400},
                },
                "escalation": {"at_pct": [75, 100], "notify": "supervisors"},
            }
        ],
    )
    await upsert(
        s,
        Queue,
        [
            {"id": sid("queue", n), "name": n, "active": True, "languages": langs, "calendar_id": cal_id, "sla_policy_id": sla_id}
            for n, langs, _ in QUEUES
        ],
    )
    members = []
    for qname, _, users in QUEUES:
        for u in users:
            members.append(
                {
                    "id": sid("member", qname, u),
                    "queue_id": sid("queue", qname),
                    "staff_id": sid("staff", u),
                    "max_load": 8,
                    "role": "supervisor" if u.startswith("supervisor") else "agent",
                    "skills": SKILLS[qname],
                }
            )
    await upsert(s, QueueMember, members)
    await upsert(
        s,
        RoutingRule,
        [
            {"id": sid("rule", str(o)), "priority_order": o, "conditions": c, "queue_id": sid("queue", q), "active": True}
            for o, c, q in RULES
        ],
    )

    tpl = []
    for code, cat, prm, en, zu in TEMPLATES:
        for lang, body in (("en", en), ("zu", zu)):
            tpl.append(
                {
                    "id": sid("template", code, lang),
                    "code": code,
                    "channel": "any",
                    "language": lang,
                    "category": cat,
                    "body": body,
                    "params": prm,
                    "provider_status": "approved",
                    "is_enabled": True,
                }
            )
    await upsert(s, NotificationTemplate, tpl)
    for key, name, campus, dur, buf, cap, venue, bring, rosters in SERVICES:
        await upsert(
            s,
            Service,
            [
                {
                    "id": sid("service", key),
                    "name": name,
                    "campus_id": sid("campus", campus),
                    "duration_min": dur,
                    "buffer_min": buf,
                    "capacity": cap,
                    "min_notice_hours": 2,
                    "max_days_ahead": 30,
                    "cancel_cutoff_hours": 4,
                    "active": True,
                    "venue": venue,
                    "what_to_bring": bring,
                    "owner_id": sid("staff", "appointments.nosipho"),
                }
            ],
        )
        await upsert(
            s,
            ServiceRoster,
            [
                {
                    "id": sid("roster", key, who, str(day)),
                    "service_id": sid("service", key),
                    "staff_id": sid("staff", who),
                    "weekday": day,
                    "start_time": dt.time.fromisoformat(a),
                    "end_time": dt.time.fromisoformat(b),
                    "venue": venue,
                }
                for who, days, a, b in rosters
                for day in days
            ],
        )
    doc_tpl = sid("template", "document_ready", "en")
    await upsert(
        s,
        DocumentType,
        [
            {
                "id": sid("doctype", code),
                "code": code,
                "name": name,
                "owner_id": sid("staff", "documents.faith"),
                "eligibility": elig,
                "fee": Decimal(fee),
                "sla_hours": hours,
                "auto_fulfil": auto,
                "requires_approval": appr,
                "evidence_required": ev,
                "template_id": doc_tpl,
                "active": True,
                "description": desc,
            }
            for code, name, fee, hours, auto, appr, ev, elig, desc in DOCUMENT_TYPES
        ],
    )
    consent_texts = {
        "service": (
            "We send you messages about your studies, requests and appointments. Reply STOP to stop non-essential messages.",
            "Sikuthumelela imilayezo mayelana nezifundo zakho, izicelo nezikhathi zokubonana. Phendula ngo-STOP ukuze umise imilayezo engabalulekile.",
        ),
        "marketing": (
            "We may tell you about College events and opportunities. You can switch this off at any time.",
            "Singakutshela ngemicimbi namathuba eKolishi. Ungakucisha lokhu noma nini.",
        ),
        "research": (
            "We may invite you to anonymous surveys that help improve College services.",
            "Singakumema ezinhlolweni ezingaziwa ezisiza ukuthuthukisa izinsizakalo zeKolishi.",
        ),
    }
    await upsert(
        s,
        ConsentText,
        [
            {
                "id": sid("consent", p, lang),
                "purpose": p,
                "version": 1,
                "language": lang,
                "body": body,
                "effective_from": dt.date(2026, 1, 1),
            }
            for p, (en, zu) in consent_texts.items()
            for lang, body in (("en", en), ("zu", zu))
        ],
    )
    await upsert(
        s,
        CannedResponse,
        [
            {
                "id": sid("canned", t),
                "title": t,
                "body_md": b,
                "language": "en",
                "category": c,
                "shared": True,
                "usage_count": 0,
                "owner_id": sid("staff", "supervisor.lindiwe"),
            }
            for t, b, c in CANNED
        ],
    )
    return {"students": len(students), "staff": len(staff_rows)}


async def seed_articles() -> int:
    """Articles go through the real workflow: draft by the editor, approval and publishing by the knowledge manager."""
    from concierge.modules.knowledge import service as knowledge

    d = container.deps()
    editor = Principal(sid("staff", "editor.sizwe"), "staff", frozenset({"content_editor"}))
    km = Principal(sid("staff", "km.ruth"), "staff", frozenset({"knowledge_manager"}))
    n = 0
    for key, title, cat, kind, body, zu in ARTICLES:
        async with d.db.unit_of_work(DbContext.system()) as s:
            existing = (await s.execute(select(Article.id).where(Article.slug == knowledge.domain.slugify(title)))).scalar()
            if existing is not None:  # already seeded: make sure its chunks exist
                await knowledge.embed_article(s, existing)
                continue
            a = await knowledge.create(
                s,
                editor,
                knowledge.ArticleInput(
                    title=title,
                    body_md=body,
                    category=cat,
                    department="Student Services",
                    owner_id=km.id,
                    review_by=clock.today_sast() + dt.timedelta(days=180),
                    kind=kind,
                    tags=[key],
                ),
            )
            await s.flush()
            await knowledge.submit(s, editor, a.id)
            await knowledge.approve(s, km, a.id)
            await knowledge.publish(s, km, a.id)
            if zu:
                await knowledge.save_translation(s, editor, a.id, "zu", zu[0], zu[1])
                await knowledge.save_translation(s, km, a.id, "zu", zu[0], zu[1], approve=True)
            aid = a.id
        async with d.db.unit_of_work(DbContext.system()) as s:
            await knowledge.embed_article(s, aid)
        n += 1
    return n


async def main() -> None:
    settings = get_settings()
    container.build(settings)
    import concierge.workers.tasks  # noqa: F401

    async with container.deps().db.unit_of_work(DbContext.system()) as s:
        counts = await seed(s)
    counts["articles"] = await seed_articles()
    from concierge.shared import jobs

    runner = jobs.runner()
    if hasattr(runner, "drain"):
        await runner.drain()
    print(f"Seeded: {counts}")
    print("Demo student: 20230001, date of birth 2004/03/21, mobile +27710000001")
    print("Staff sign-in (local): agent.thandi, supervisor.lindiwe, km.ruth, editor.sizwe, admin.kevin")
    await container.deps().db.dispose()


if __name__ == "__main__":
    asyncio.run(main())
