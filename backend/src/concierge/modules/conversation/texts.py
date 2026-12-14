"""Bot wording, rendered by deterministic templates (ADR-CC-01: live values are never written by a model).

Every template exists in English and isiZulu (FR-CC-CV-04). The isiZulu wording is a first draft for review by a
bilingual editor before go-live (ASSUMED, see docs/decisions.md). Money is shown as "R 1 234,56" and dates as
yyyy/MM/dd (South African conventions); times are in SAST.

Status templates always end with the source and "as at" time and the "talk to someone" offer (FR-CC-SD-09); a test
asserts that every status template contains the as_at line.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from concierge.shared import clock

LANGUAGES = ("en", "zu")


def money(v: Any) -> str:
    d = Decimal(str(v)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    whole, frac = f"{abs(d):.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return f"{sign}R {' '.join(groups)},{frac}"


def date(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, dt.datetime):
        v = v.astimezone(clock.SAST).date()
    return v.strftime("%Y/%m/%d")


def time_(v: Any) -> str:
    return v.astimezone(clock.SAST).strftime("%H:%M") if v else "-"


def when(v: Any) -> str:
    return f"{date(v)} {time_(v)}" if v else "-"


_env = SandboxedEnvironment(
    undefined=StrictUndefined, autoescape=False
)  # newlines after block tags are meaningful in these texts
_env.filters.update(money=money, date=date, time=time_, when=when)

AS_AT = {
    "en": "Source: {{ source }}, as at {{ as_at|when }}.{% if stale %} The system is not answering right now, so this is the last value we have.{% endif %}",
    "zu": "Umthombo: {{ source }}, kusukela ngo-{{ as_at|when }}.{% if stale %} Uhlelo aluphenduli manje, ngakho lesi yisimo sokugcina esinaso.{% endif %}",
}

T: dict[str, dict[str, str]] = {
    "en": {
        "welcome": "Hi{% if name %} {{ name }}{% endif %}, I am the College assistant. How can I help?",
        "menu": "Choose an option or type your question.",
        "menu.status": "My fees and funding",
        "menu.timetable": "Timetable and exams",
        "menu.results": "My results",
        "menu.question": "Ask a question",
        "menu.ticket": "My requests",
        "menu.human": "Talk to someone",
        "status.choose": "Which status do you want to see?",
        "opt.fees": "Fee balance",
        "opt.funding": "Funding (NSFAS)",
        "opt.stipend": "Stipend",
        "opt.registration": "Registration",
        "opt.timetable": "Class timetable",
        "opt.exams": "Exam timetable",
        "opt.dates": "Important dates",
        "ask_question": "Type your question and I will look in the College's approved information.",
        "link.need": "To show your personal information I first need to check it is you. What is your student number?",
        "link.dob": "Thank you. What is your date of birth? Use the format yyyy/mm/dd.",
        "link.dob_invalid": "I could not read that date. Please use the format yyyy/mm/dd, for example 2004/03/21.",
        "link.number_invalid": "That does not look like a student number. Please check it and try again.",
        "link.code_sent": "If these details match our records, we sent a 6-digit code by SMS to the number ending {{ ending }}. Type the code here. It expires in {{ minutes }} minutes.",
        "link.code_invalid": "That code is not right.{% if remaining %} You have {{ remaining }} tries left.{% endif %}",
        "link.locked": "Too many wrong codes. Try again in 15 minutes or type 'agent' to ask someone to help.",
        "link.rate_limited": "You have asked for too many codes. Please try again later or type 'agent' for help.",
        "link.done": "Thank you, your number is now linked to your student record.",
        "link.conflict": "This number is already linked to another student. I have passed this to a staff member to check.",
        "fees": "Your fee balance is {{ balance|money }}.{% if due_date %} {{ due_amount|money }} is due by {{ due_date|date }}.{% endif %}\nPayment reference: {{ payment_reference }}{% if last_payments %}\nLast payment: {{ last_payments[0].amount|money }} on {{ last_payments[0].paid_on|date }}.{% endif %}",
        "timetable": "{% if sessions %}Your classes for the next 7 days:{% for s in sessions[:8] %}\n{{ s.starts_at|date }} {{ s.starts_at|time }}-{{ s.ends_at|time }} {{ s.subject }}, {{ s.venue }} ({{ s.lecturer }}){% if s.changed %} CHANGED: {{ s.change_note }}{% endif %}{% endfor %}{% else %}You have no classes in the next 7 days.{% endif %}",
        "results": "{% if periods %}Your released results:{% for p in periods %}\n{{ p.period }}:{% for r in p.subjects %}\n- {{ r.subject }}: {{ r.mark }}% ({{ r.outcome }}){% endfor %}{% endfor %}{% else %}No results have been released for you yet.{% endif %}",
        "funding": "{{ funder }} funding: {{ status_text }}{% if outstanding_documents %}\nStill needed: {{ outstanding_documents|join(', ') }}.{% endif %}",
        "funding.approved": "approved.",
        "funding.pending_documents": "waiting for documents from you.",
        "funding.in_evaluation": "your application is being evaluated.",
        "funding.not_approved": "not approved. You can appeal through the funder.",
        "funding.appeal": "your appeal is being considered.",
        "funding.not_funded": "you do not have funding on record.",
        "funding.unknown": "please contact the funding office for your current status.",
        "stipend": "{% if status == 'not_applicable' %}There is no stipend on record for you.{% else %}Stipend for {{ period }}: {{ status|replace('_', ' ') }}.{% if expected_on %} Expected payment date: {{ expected_on|date }}.{% endif %}{% endif %}",
        "registration": "Registration: {{ status|replace('_', ' ') }}.\nProgramme: {{ programme }}, {{ level }}.\nCampus: {{ campus }}.",
        "dates": "Important dates:{% for name, d in key_dates %}\n- {{ name }}: {{ d|date }}{% endfor %}",
        "exams": "{% if exams %}Your exams:{% for subj, at, venue in exams %}\n- {{ subj }}: {{ at|when }}, {{ venue }}{% endfor %}{% else %}No exams are scheduled for you yet.{% endif %}",
        "unavailable": "I cannot get your {{ what }} right now because the system is not answering. Would you like me to log a request for someone to follow up?",
        "offer_human": "Talk to someone",
        "offer_menu": "Main menu",
        "offer_ticket": "Log a request",
        "dont_know": "I do not know the answer to that. Would you like to ask someone at the College?",
        "answer": "{{ answer }}\n\nSource: {{ titles|join('; ') }}",
        "answer_en_only": "I do not have this in isiZulu yet, so here it is in English:\n\n{{ answer }}\n\nSource: {{ titles|join('; ') }}",
        "clarify": "Sorry, I did not understand. Did you mean one of these?",
        "clarify_generic": "Sorry, I did not understand. Choose an option or say it in a different way.",
        "refuse_other": "I can only share information about you, after checking it is you. I cannot share anyone else's information.",
        "refuse_injection": "I can only help with College questions and your own student information.",
        "handover": "I am passing you to a staff member. Your reference is {{ ref }}.{% if open %} Expected wait: about {{ minutes }} minutes.{% elif next_open %} The office is closed now. Someone will reply from {{ next_open|when }}.{% endif %}",
        "handover_dup": "You already have an open request about this ({{ ref }}). I have added your message to it.",
        "handover_waiting": "Your message has been passed to the staff member handling {{ ref }}.",
        "welfare": "Thank you for telling us. You are not alone and help is available now.\n{{ oncall }}\nSADAG 24-hour helpline: 0800 567 567. Emergency: 112.\nA staff member has been alerted and will contact you as soon as possible (reference {{ ref }}).",
        "abuse": "Please keep the conversation respectful. I am passing you to a staff member.",
        "language_set": "I will reply in English from now on.",
        "language_choose": "Which language do you prefer?",
        "cancelled": "Cancelled. What else can I help with?",
        "timeout": "Your earlier conversation timed out, so let's start again.",
        "thanks": "You're welcome. Type 'menu' at any time.",
        "help": "I can show your fees, funding, timetable and results, answer College questions, and pass you to staff. Type 'menu' for options, 'agent' for a person, 'STOP' to stop messages.",
        "stopped": "You will not receive further non-essential messages on this number. Reply START to receive service messages again.",
        "started": "Service messages are switched on again for this number.",
        "tickets": "{% if tickets %}Your requests:{% for t in tickets %}\n- {{ t.ref }}: {{ t.subject }} ({{ t.status|replace('_', ' ') }}){% endfor %}{% else %}You have no open requests.{% endif %}",
        "update_contact": "To change your contact details, send the new number or email address. A staff member checks it against your records before anything changes.",
        "update_contact_done": "Thank you. Request {{ ref }} was logged. Your details will only change after staff have checked them.",
        "media_received": "Thank you, we received your file.",
        "media_infected": "We could not accept that file because it failed a security check. Please send a clean copy.",
        "media_unsupported": "We can only accept photos (JPEG, PNG) and PDF files up to 10 MB.",
        "appointment": "You can book an appointment in the student app under Appointments, or I can pass you to a staff member.",
        "document": "You can request letters and proof of registration in the student app under Documents, or I can pass you to a staff member.",
        "resolved": "Your request {{ ref }} was marked as resolved. How would you rate the help you got? Reply with a number from 1 (poor) to 5 (excellent).",
        "rated": "Thank you for your feedback.",
        "blocked": "",
    },
    "zu": {
        "welcome": "Sawubona{% if name %} {{ name }}{% endif %}, ngingumsizi weKolishi. Ngingakusiza ngani?",
        "menu": "Khetha okukodwa noma ubhale umbuzo wakho.",
        "menu.status": "Izimali noxhaso",
        "menu.timetable": "Isikhathi sezifundo",
        "menu.results": "Imiphumela yami",
        "menu.question": "Buza umbuzo",
        "menu.ticket": "Izicelo zami",
        "menu.human": "Khuluma nomuntu",
        "status.choose": "Yisiphi isimo ofuna ukusibona?",
        "opt.fees": "Ibhalansi yezimali",
        "opt.funding": "Uxhaso (NSFAS)",
        "opt.stipend": "Isibonelelo",
        "opt.registration": "Ukubhalisa",
        "opt.timetable": "Isikhathi samakilasi",
        "opt.exams": "Uhlelo lwezivivinyo",
        "opt.dates": "Izinsuku ezibalulekile",
        "ask_question": "Bhala umbuzo wakho ngizobheka emininingwaneni egunyaziwe yeKolishi.",
        "link.need": "Ukuze ngikubonise imininingwane yakho, kufanele ngiqinisekise ukuthi nguwe. Ithini inombolo yakho yomfundi?",
        "link.dob": "Ngiyabonga. Wazalwa nini? Sebenzisa u-yyyy/mm/dd.",
        "link.dob_invalid": "Angikwazanga ukufunda lolo suku. Sicela usebenzise u-yyyy/mm/dd, isibonelo 2004/03/21.",
        "link.number_invalid": "Lokhu akubukeki njengenombolo yomfundi. Sicela uhlole bese uzama futhi.",
        "link.code_sent": "Uma le mininingwane ifana namarekhodi ethu, sithumele ikhodi yezinombolo ezi-6 nge-SMS kunombolo egcina ngo-{{ ending }}. Bhala ikhodi lapha. Iphelelwa yisikhathi emizuzwini engu-{{ minutes }}.",
        "link.code_invalid": "Leyo khodi ayilungile.{% if remaining %} Usenamathuba angu-{{ remaining }}.{% endif %}",
        "link.locked": "Amakhodi amaningi angalungile. Zama futhi emizuzwini engu-15 noma ubhale 'agent' ukuze uthole usizo.",
        "link.rate_limited": "Ucele amakhodi amaningi kakhulu. Sicela uzame emuva kwesikhashana noma ubhale 'agent'.",
        "link.done": "Ngiyabonga, inombolo yakho manje ixhumene nerekhodi lakho lomfundi.",
        "link.conflict": "Le nombolo isixhunywe komunye umfundi. Ngidlulisele lokhu kumsebenzi ukuze ahlole.",
        "fees": "Ibhalansi yakho yezimali ngu-{{ balance|money }}.{% if due_date %} U-{{ due_amount|money }} kufanele ukhokhwe ngo-{{ due_date|date }}.{% endif %}\nInkomba yokukhokha: {{ payment_reference }}{% if last_payments %}\nInkokhelo yokugcina: {{ last_payments[0].amount|money }} ngo-{{ last_payments[0].paid_on|date }}.{% endif %}",
        "timetable": "{% if sessions %}Amakilasi akho ezinsukwini ezi-7 ezizayo:{% for s in sessions[:8] %}\n{{ s.starts_at|date }} {{ s.starts_at|time }}-{{ s.ends_at|time }} {{ s.subject }}, {{ s.venue }} ({{ s.lecturer }}){% if s.changed %} KUSHINTSHIWE: {{ s.change_note }}{% endif %}{% endfor %}{% else %}Awunawo amakilasi ezinsukwini ezi-7 ezizayo.{% endif %}",
        "results": "{% if periods %}Imiphumela yakho ekhishiwe:{% for p in periods %}\n{{ p.period }}:{% for r in p.subjects %}\n- {{ r.subject }}: {{ r.mark }}% ({{ r.outcome }}){% endfor %}{% endfor %}{% else %}Ayikakhishwa imiphumela yakho.{% endif %}",
        "funding": "Uxhaso lwe-{{ funder }}: {{ status_text }}{% if outstanding_documents %}\nKusadingeka: {{ outstanding_documents|join(', ') }}.{% endif %}",
        "funding.approved": "lugunyaziwe.",
        "funding.pending_documents": "lulinde imibhalo evela kuwe.",
        "funding.in_evaluation": "isicelo sakho siyahlolwa.",
        "funding.not_approved": "alugunyazwanga. Ungadlulisa isikhalazo kumxhasi.",
        "funding.appeal": "isikhalazo sakho siyacutshungulwa.",
        "funding.not_funded": "awunalo uxhaso olurekhodiwe.",
        "funding.unknown": "sicela uxhumane nehhovisi loxhaso ukuze uthole isimo sakho.",
        "stipend": "{% if status == 'not_applicable' %}Asikho isibonelelo esirekhodiwe sakho.{% else %}Isibonelelo sika-{{ period }}: {{ status|replace('_', ' ') }}.{% if expected_on %} Usuku olulindelekile lokukhokha: {{ expected_on|date }}.{% endif %}{% endif %}",
        "registration": "Ukubhalisa: {{ status|replace('_', ' ') }}.\nUhlelo: {{ programme }}, {{ level }}.\nIkhampasi: {{ campus }}.",
        "dates": "Izinsuku ezibalulekile:{% for name, d in key_dates %}\n- {{ name }}: {{ d|date }}{% endfor %}",
        "exams": "{% if exams %}Izivivinyo zakho:{% for subj, at, venue in exams %}\n- {{ subj }}: {{ at|when }}, {{ venue }}{% endfor %}{% else %}Azikabekwa izivivinyo zakho.{% endif %}",
        "unavailable": "Angikwazi ukuthola i-{{ what }} yakho manje ngoba uhlelo aluphenduli. Ungathanda ngifake isicelo ukuze umuntu akulandelele?",
        "offer_human": "Khuluma nomuntu",
        "offer_menu": "Imenyu",
        "offer_ticket": "Faka isicelo",
        "dont_know": "Angiyazi impendulo yalokho. Ungathanda ukubuza umuntu eKolishi?",
        "answer": "{{ answer }}\n\nUmthombo: {{ titles|join('; ') }}",
        "answer_en_only": "Angikabi nakho lokhu ngesiZulu, ngakho nakhu ngesiNgisi:\n\n{{ answer }}\n\nUmthombo: {{ titles|join('; ') }}",
        "clarify": "Uxolo, angiqondanga. Ingabe ubusho okukodwa kwalokhu?",
        "clarify_generic": "Uxolo, angiqondanga. Khetha okukodwa noma ukusho ngenye indlela.",
        "refuse_other": "Ngingabelana kuphela ngemininingwane yakho, ngemuva kokuqinisekisa ukuthi nguwe. Angikwazi ukwabelana ngemininingwane yomunye umuntu.",
        "refuse_injection": "Ngingasiza kuphela ngemibuzo yeKolishi nemininingwane yakho njengomfundi.",
        "handover": "Ngikudlulisela kumsebenzi. Inkomba yakho ngu-{{ ref }}.{% if open %} Isikhathi sokulinda: cishe imizuzu engu-{{ minutes }}.{% elif next_open %} Ihhovisi livaliwe manje. Umuntu uzophendula kusukela ngo-{{ next_open|when }}.{% endif %}",
        "handover_dup": "Usunesicelo esivulekile ngalokhu ({{ ref }}). Ngengeze umlayezo wakho kuso.",
        "handover_waiting": "Umlayezo wakho udluliselwe kumsebenzi ophethe u-{{ ref }}.",
        "welfare": "Siyabonga ngokusitshela. Awuwedwa futhi usizo lukhona manje.\n{{ oncall }}\nUlayini wosizo we-SADAG wamahora angu-24: 0800 567 567. Isimo esiphuthumayo: 112.\nUmsebenzi wazisiwe futhi uzokuthinta ngokushesha (inkomba {{ ref }}).",
        "abuse": "Sicela ukhulume ngenhlonipho. Ngikudlulisela kumsebenzi.",
        "language_set": "Ngizophendula ngesiZulu kusukela manje.",
        "language_choose": "Yiluphi ulimi oluthandayo?",
        "cancelled": "Kukhanseliwe. Ngingakusiza ngani futhi?",
        "timeout": "Ingxoxo yakho yangaphambili iphelelwe yisikhathi, ake siqale kabusha.",
        "thanks": "Wamukelekile. Bhala 'menu' noma nini.",
        "help": "Ngingakubonisa izimali, uxhaso, isikhathi sezifundo nemiphumela, ngiphendule imibuzo yeKolishi, futhi ngikudlulisele kumsebenzi. Bhala 'menu', 'agent' ukuze uthole umuntu, 'STOP' ukuze umise imilayezo.",
        "stopped": "Ngeke usathola imilayezo engabalulekile kule nombolo. Phendula ngo-START ukuze uthole imilayezo yesevisi futhi.",
        "started": "Imilayezo yesevisi ivuliwe futhi kule nombolo.",
        "tickets": "{% if tickets %}Izicelo zakho:{% for t in tickets %}\n- {{ t.ref }}: {{ t.subject }} ({{ t.status|replace('_', ' ') }}){% endfor %}{% else %}Awunazo izicelo ezivulekile.{% endif %}",
        "update_contact": "Ukuze ushintshe imininingwane yokuxhumana, thumela inombolo entsha noma i-imeyili. Umsebenzi uyayihlola ngaphambi kokuthi kushintshwe noma yini.",
        "update_contact_done": "Ngiyabonga. Isicelo {{ ref }} sifakiwe. Imininingwane yakho izoshintsha kuphela ngemuva kokuthi abasebenzi beyihlolile.",
        "media_received": "Ngiyabonga, sithole ifayela lakho.",
        "media_infected": "Asikwazanga ukwamukela lelo fayela ngoba lehlulekile ekuhlolweni kwezokuphepha. Sicela uthumele ikhophi ehlanzekile.",
        "media_unsupported": "Samukela kuphela izithombe (JPEG, PNG) namafayela e-PDF afinyelela ku-10 MB.",
        "appointment": "Ungabhuka isikhathi ku-app yomfundi ngaphansi kwe-Appointments, noma ngikudlulisele kumsebenzi.",
        "document": "Ungacela izincwadi nobufakazi bokubhalisa ku-app yomfundi ngaphansi kwe-Documents, noma ngikudlulisele kumsebenzi.",
        "resolved": "Isicelo sakho {{ ref }} simakwe njengesixazululiwe. Ungalikala kanjani usizo olutholile? Phendula ngenombolo kusuka ku-1 (kubi) kuya ku-5 (kuhle kakhulu).",
        "rated": "Siyabonga ngombono wakho.",
        "blocked": "",
    },
}

STATUS_TEMPLATES = ("fees", "timetable", "results", "funding", "stipend", "registration", "dates", "exams")
SOURCES = {
    "fees": "Finance system",
    "timetable": "Student information system",
    "results": "Student information system",
    "funding": "Funding office",
    "stipend": "StipendSecure",
    "registration": "Student information system",
    "dates": "Academic calendar",
    "exams": "Exam timetable",
}


def t(key: str, language: str, **data: Any) -> str:
    lang = language if language in T and key in T[language] else "en"
    return _env.from_string(T[lang][key]).render(**data).strip()


def status_text(key: str, language: str, as_at: dt.datetime | None, stale: bool = False, **data: Any) -> str:
    """A status reply always carries the source and time (FR-CC-SD-09)."""
    lang = language if language in T else "en"
    body = t(key, lang, **data)
    tail = _env.from_string(AS_AT[lang]).render(
        source=SOURCES.get(key, "College systems"), as_at=as_at or clock.now(), stale=stale
    )
    return f"{body}\n{tail}"
