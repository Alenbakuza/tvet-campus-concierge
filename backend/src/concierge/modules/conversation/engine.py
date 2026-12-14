"""Conversation engine (section 4.5 "Handling an inbound message", FR-CC-CV-04..10, FR-CC-KB-04/05, FR-CC-SD-*).

One inbound message is processed in one transaction while holding a per-conversation advisory lock, so two
messages from the same student are handled in order and never interleave. The order of checks is fixed:

 1. keywords that must always work (STOP, START, HELP, STATUS, cancel, menu);
 2. a conversation that is with an agent forwards the message to the ticket (welfare still escalates);
 3. safety: welfare keywords, abuse, frustration and requests for a human, before any model call;
 4. language switch;
 5. the active flow (identity link, contact update, rating) consumes the message;
 6. a button or list reply maps straight to an intent;
 7. refusals: prompt injection and questions about another person (FR-CC-SD-10);
 8. intent classification on redacted text; below the confidence threshold the bot asks once, then hands over;
 9. the intent runs: a status tool (only with a VerifiedStudent), a knowledge answer with citations or
    "I do not know", or a handover with wait time.

The model never sees personal data: text is redacted before classification and retrieval, and live values are
rendered by templates (texts.py), never by the model.
"""

from __future__ import annotations

import base64
import datetime as dt
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.integrations.ai_gateway import Passage
from concierge.modules.channels.adapters import Reply
from concierge.modules.consent import service as consent
from concierge.modules.conversation import texts
from concierge.modules.conversation.texts import t
from concierge.modules.identity import service as identity
from concierge.modules.identity.domain import VerifiedStudent
from concierge.modules.knowledge import service as knowledge
from concierge.modules.nlu import safety
from concierge.modules.nlu.redaction import redact
from concierge.modules.selfservice import service as selfservice
from concierge.modules.ticketing import service as ticketing
from concierge.shared import clock, realtime
from concierge.shared.audit import SYSTEM, Actor
from concierge.shared.errors import Conflict, OtpInvalid, OtpRateLimited, ValidationFailed
from concierge.shared.ids import new_id
from concierge.shared.models import (
    Conversation,
    FlowRun,
    IntentLog,
    Message,
    Session,
    Ticket,
    TicketMessage,
    UnansweredQuestion,
)
from concierge.shared.params import params

log = logging.getLogger(__name__)

PERSONAL_INTENTS = {
    "check_balance",
    "timetable",
    "results",
    "funding_status",
    "stipend_status",
    "registration_status",
    "exam_timetable",
    "ticket_status",
    "update_contact",
    "important_dates_personal",
}
INTENT_CATEGORY = {
    "check_balance": "fees",
    "funding_status": "funding",
    "stipend_status": "stipends",
    "results": "results",
    "timetable": "timetable",
    "exam_timetable": "timetable",
    "registration_status": "registration",
    "important_dates": "registration",
    "complaint": "complaints",
    "update_contact": "registration",
    "request_document": "documents",
    "book_appointment": "other",
    "faq": "other",
}
STATUS_TOOL = {
    "check_balance": "fees",
    "timetable": "timetable",
    "results": "results",
    "funding_status": "funding",
    "stipend_status": "stipend",
    "registration_status": "registration",
    "exam_timetable": "exams",
    "important_dates_personal": "dates",
}
WHAT = {
    "fees": {"en": "fee balance", "zu": "ibhalansi yezimali"},
    "timetable": {"en": "timetable", "zu": "isikhathi sezifundo"},
    "results": {"en": "results", "zu": "imiphumela"},
    "funding": {"en": "funding status", "zu": "isimo soxhaso"},
    "stipend": {"en": "stipend status", "zu": "isimo sesibonelelo"},
    "registration": {"en": "registration details", "zu": "imininingwane yokubhalisa"},
    "exams": {"en": "exam timetable", "zu": "uhlelo lwezivivinyo"},
    "dates": {"en": "important dates", "zu": "izinsuku"},
}
LANG_WORDS = {"isizulu": "zu", "zulu": "zu", "zu": "zu", "english": "en", "isingisi": "en", "en": "en"}
CANCEL_WORDS = {"cancel", "stop flow", "khansela", "yeka"}
MENU_WORDS = {"menu", "main menu", "imenyu", "0", "start over", "#"}
DATE_RE = re.compile(r"^\s*(\d{4})[/\-. ](\d{1,2})[/\-. ](\d{1,2})\s*$")
DATE_DMY_RE = re.compile(r"^\s*(\d{1,2})[/\-. ](\d{1,2})[/\-. ](\d{4})\s*$")


@dataclass
class Inbound:
    message_id: uuid.UUID
    text: str
    reply_id: str | None = None
    address: str | None = None  # E.164 for WhatsApp/SMS
    has_media: bool = False


@dataclass
class Turn:
    session: AsyncSession
    conv: Conversation
    sess: Session
    msg: Inbound
    vs: VerifiedStudent | None
    ctx: dict[str, Any]
    replies: list[Reply] = field(default_factory=list)
    route: str | None = None

    @property
    def lang(self) -> str:
        return self.conv.language or "en"

    def say(self, key: str, *, options: list[tuple[str, str]] | None = None, **data: Any) -> None:
        self.replies.append(Reply(text=t(key, self.lang, **data), options=options or []))

    def opt(self, key: str) -> str:
        return t(key, self.lang)


# ------------------------------------------------------------------------------------------------ entry point


async def lock_conversation(session: AsyncSession, key: str) -> None:
    """Per-conversation ordering: a transaction-scoped advisory lock keyed by the address or conversation."""
    from sqlalchemy import func

    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(f"conv:{key}", 0))))


async def active_session(session: AsyncSession, conv: Conversation, now: dt.datetime) -> tuple[Session, bool]:
    """Return the open session, ending it first when it has been idle longer than the TTL (FR-CC-CV-05)."""
    ttl = int(await params.get(session, "session.ttl_minutes"))
    sess = (
        await session.execute(
            select(Session)
            .where(Session.conversation_id == conv.id, Session.ended_at.is_(None))
            .order_by(Session.started_at.desc())
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    timed_out = False
    if sess is not None:
        last = (sess.context or {}).get("last_at")
        idle_since = dt.datetime.fromisoformat(last) if last else sess.started_at
        if now - idle_since > dt.timedelta(minutes=ttl):
            timed_out = bool((sess.context or {}).get("flow"))
            await _end_flow(session, sess.context or {}, "cancelled")
            sess.ended_at, sess.end_reason = now, "timeout"
            sess = None
    if sess is None:
        sess = Session(id=new_id(), conversation_id=conv.id, started_at=now, context={})
        session.add(sess)
        await session.flush()
    return sess, timed_out


async def handle(session: AsyncSession, conv: Conversation, msg: Inbound, vs: VerifiedStudent | None) -> list[Reply]:
    """Process one stored inbound message and return the bot replies (the caller stores and delivers them)."""
    now = clock.now()
    sess, timed_out = await active_session(session, conv, now)
    turn = Turn(session, conv, sess, msg, vs, dict(sess.context or {}))
    if timed_out:
        turn.say("timeout")
    try:
        await _dispatch(turn)
    finally:
        turn.ctx["last_at"] = clock.now().isoformat()
        if turn.replies and turn.replies[-1].options:
            turn.ctx["last_options"] = [{"id": i, "title": ti} for i, ti in turn.replies[-1].options]
        elif turn.replies:
            turn.ctx.pop("last_options", None)
        if turn.sess.ended_at is None:
            turn.sess.context = turn.ctx
    return turn.replies


async def _dispatch(turn: Turn) -> None:
    text = (turn.msg.text or "").strip()
    norm = " ".join(text.lower().split()).strip(".!?")
    upper = text.strip().upper()

    # 1. keywords that always work
    if upper in ("STOP", "STOPALL", "UNSUBSCRIBE", "END", "QUIT") and turn.conv.channel != "pwa":
        if turn.conv.student_id:
            await consent.stop_keyword(turn.session, turn.conv.student_id, turn.conv.channel)
        turn.say("stopped")
        return
    if upper in ("START", "UNSTOP") and turn.conv.channel != "pwa":
        if turn.conv.student_id:
            await consent.start_keyword(turn.session, turn.conv.student_id, turn.conv.channel)
        turn.say("started")
        return
    if upper in ("HELP", "USIZO"):
        turn.say("help", options=_menu_options(turn)[:3] if turn.conv.channel != "sms" else None)
        return

    # 2. with an agent: forward to the ticket
    if turn.conv.state in ("waiting_agent", "with_agent") and turn.conv.ticket_id:
        await _forward_to_ticket(turn, text)
        return

    if norm in CANCEL_WORDS or turn.msg.reply_id == "menu" or norm in MENU_WORDS:
        had_flow = bool(turn.ctx.get("flow"))
        await _end_flow(turn.session, turn.ctx, "cancelled")
        _clear_flow(turn.ctx)
        if norm in CANCEL_WORDS and had_flow:
            turn.say("cancelled", options=_menu_options(turn))
        else:
            await _menu(turn)
        return

    # 3. safety before any model call
    sig = safety.assess(text)
    if sig.welfare:
        await _welfare(turn, text)
        return
    if sig.abuse:
        turn.say("abuse")
        await handover(turn, "complaints", priority="high", reason="abuse")
        return
    if (sig.human and len(norm.split()) <= 8) or turn.msg.reply_id == "human":
        await handover(turn, _category_hint(turn), priority="high" if sig.frustration else "normal", reason="requested")
        return
    if sig.frustration:
        await handover(turn, _category_hint(turn), priority="high", reason="frustration")
        return

    # 4. language
    if (turn.msg.reply_id or "").startswith("lang:") or norm in LANG_WORDS:
        lang = (turn.msg.reply_id or "").removeprefix("lang:") if turn.msg.reply_id else LANG_WORDS[norm]
        await _set_language(turn, lang if lang in texts.LANGUAGES else "en")
        return

    # 5. an active flow consumes the message
    flow = turn.ctx.get("flow")
    if flow == "link":
        await _link_flow(turn, text)
        return
    if flow == "contact":
        await _contact_flow(turn, text)
        return
    if flow == "rate":
        if await _rate_flow(turn, text):
            return

    # 6. buttons and lists
    rid = turn.msg.reply_id
    if rid is None and turn.conv.channel == "sms" and turn.ctx.get("last_options"):
        from concierge.modules.channels.adapters import map_numbered_reply

        rid = map_numbered_reply(text, turn.ctx["last_options"])
    if rid:
        if rid.startswith("m:"):
            await _menu_choice(turn, rid[2:])
            return
        if rid.startswith("i:"):
            await run_intent(turn, rid[2:], confidence=1.0)
            return
        if rid == "ticket":
            await handover(turn, _category_hint(turn), reason="offered")
            return

    if turn.msg.has_media and not text:
        turn.say("media_received", options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))])
        return

    # 7. refusals
    if safety.is_injection(text):
        await _log_intent(turn, "refuse_injection", 1.0, redact(text).text, "refuse")
        turn.say("refuse_injection", options=_menu_options(turn)[:3])
        return
    if safety.asks_about_other_person(text):
        await _log_intent(turn, "refuse_other", 1.0, redact(text).text, "refuse")
        await deps().audit.write(
            turn.session,
            actor=_actor(turn),
            action="data.refused_other_person",
            resource_kind="conversation",
            resource_id=turn.conv.id,
            outcome="denied",
        )
        turn.say("refuse_other")
        return

    # 8. classification on redacted text
    if not text:
        turn.say("clarify_generic", options=_menu_options(turn))
        return
    names = await _known_names(turn)
    red = redact(text, names)
    history = await _recent_lines(turn, 6, redacted=True)
    cls = await deps().ai.classify(red.text, history, turn.lang)
    threshold = float(await params.get(turn.session, "nlu.confidence_min"))
    if cls.confidence < threshold:
        turn.ctx["clarify"] = int(turn.ctx.get("clarify", 0)) + 1
        max_clar = int(await params.get(turn.session, "nlu.max_clarifications"))
        if turn.ctx["clarify"] >= max_clar:
            await _log_intent(turn, cls.intent, cls.confidence, red.text, "handover", cls.model_version)
            await handover(turn, _category_hint(turn), reason="not_understood")
            return
        await _log_intent(turn, cls.intent, cls.confidence, red.text, "clarify", cls.model_version)
        alts = [(f"i:{i}", _intent_title(turn, i)) for i, _ in cls.alternatives if _intent_title(turn, i)][:3]
        if alts:
            turn.say("clarify", options=alts + [("human", turn.opt("offer_human"))][: 4 - len(alts)])
        else:
            turn.say("clarify_generic", options=_menu_options(turn))
        return
    turn.ctx["clarify"] = 0
    route = (
        "rag"
        if cls.intent in ("faq", "important_dates")
        else ("handover" if cls.intent in ("talk_to_human", "complaint") else "flow")
    )
    await _log_intent(turn, cls.intent, cls.confidence, red.text, route, cls.model_version)
    await run_intent(turn, cls.intent, confidence=cls.confidence, redacted_text=red.text)


# ------------------------------------------------------------------------------------------------ intents


async def run_intent(turn: Turn, intent: str, *, confidence: float, redacted_text: str | None = None) -> None:
    turn.ctx["last_intent"] = intent
    if intent in PERSONAL_INTENTS and turn.vs is None:
        await _start_link(turn, pending_intent=intent)
        return
    match intent:
        case "greeting":
            name = None
            if turn.vs:
                p = await deps().students.get(turn.session, turn.vs.student_id)
                name = p.first_name if p else None
            turn.say("welcome", name=name)
            await _menu(turn, greet=False)
        case "menu":
            await _menu(turn)
        case "thanks":
            turn.say("thanks")
        case "talk_to_human":
            await handover(turn, _category_hint(turn), reason="requested")
        case "complaint":
            await handover(turn, "complaints", priority="high", reason="complaint")
        case "change_language":
            turn.say("language_choose", options=[("lang:en", "English"), ("lang:zu", "isiZulu")])
        case "book_appointment":
            turn.say("appointment", options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))])
        case "request_document":
            turn.say("document", options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))])
        case "ticket_status":
            await _ticket_status(turn)
        case "update_contact":
            turn.ctx.update(flow="contact", step="value")
            await _start_flow_run(turn, "update_contact", "value")
            turn.say("update_contact")
        case "faq" | "important_dates":
            answered = await answer_question(turn, redacted_text or redact(turn.msg.text).text)
            if not answered and intent == "important_dates" and turn.vs is not None:
                turn.replies.clear()
                await _status(turn, "dates")
        case _ if intent in STATUS_TOOL:
            await _status(turn, STATUS_TOOL[intent])
        case _:
            await answer_question(turn, redacted_text or redact(turn.msg.text).text)


async def _status(turn: Turn, kind: str) -> None:
    assert turn.vs is not None
    conv_id = turn.conv.id
    tool = {
        "fees": selfservice.fees,
        "timetable": selfservice.timetable,
        "results": selfservice.results,
        "funding": selfservice.funding,
        "stipend": selfservice.stipend,
        "registration": selfservice.registration,
        "exams": selfservice.registration,
        "dates": selfservice.registration,
    }[kind]
    r = await tool(turn.session, turn.vs, conv_id)
    follow = [("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))]
    if r.outcome == "unavailable" or r.data is None:
        turn.say(
            "unavailable",
            what=WHAT[kind].get(turn.lang, WHAT[kind]["en"]),
            options=[("ticket", turn.opt("offer_ticket")), ("menu", turn.opt("offer_menu"))],
        )
        turn.ctx["category_hint"] = INTENT_CATEGORY.get(turn.ctx.get("last_intent", ""), "other")
        return
    data = {k: v for k, v in r.data.items() if k != "as_at"}
    if kind == "funding":
        data["status_text"] = t(f"funding.{data.get('status', 'unknown')}", turn.lang)
    text = texts.status_text(kind, turn.lang, r.as_at, r.stale, **data)
    turn.replies.append(Reply(text=text[:1000], options=follow))


async def answer_question(turn: Turn, question: str) -> bool:
    """FR-CC-KB-04/05: hybrid retrieval over published articles, an extractive or grounded answer with the article
    cited, and "I do not know" below the relevance threshold. Returns False when it declined."""
    s = turn.session
    min_score = float(await params.get(s, "rag.score_min"))
    campus = turn.vs.campus_id if turn.vs else turn.conv.campus_id
    lang = turn.lang
    hits = [h for h in await knowledge.search(s, question, language=lang, campus_id=campus) if h.score >= min_score]
    english_fallback = False
    if not hits and lang != "en":
        hits = [h for h in await knowledge.search(s, question, language="en", campus_id=campus) if h.score >= min_score]
        english_fallback = bool(hits)
    if not hits:
        await _unanswered(turn, question, None)
        turn.say("dont_know", options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))])
        return False
    passages = [Passage(str(h.article_id), h.text, h.title) for h in hits[:3]]
    ans = await deps().ai.answer(question, passages, "en" if english_fallback else lang)
    if not ans.grounded or not ans.answer:
        await _unanswered(turn, question, hits[0].score)
        turn.say("dont_know", options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))])
        return False
    cited = [h for h in hits if str(h.article_id) in ans.article_ids] or hits[:1]
    key = "answer_en_only" if english_fallback else "answer"
    body = t(key, lang, answer=ans.answer, titles=[h.title for h in cited])
    opts = [("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))]
    turn.replies.append(
        Reply(
            text=body[:1000],
            options=opts,
            citations=[{"article_id": str(h.article_id), "slug": h.slug, "title": h.title} for h in cited],
        )
    )
    return True


async def _unanswered(turn: Turn, question: str, best: float | None) -> None:
    turn.session.add(
        UnansweredQuestion(
            id=new_id(),
            redacted_text=question[:1000],
            asked_at=clock.now(),
            language=turn.lang,
            best_score=best,
            conversation_id=turn.conv.id,
            is_sandbox=turn.conv.is_sandbox,
        )
    )


# ------------------------------------------------------------------------------------------------ menu


def _menu_options(turn: Turn) -> list[tuple[str, str]]:
    return [
        ("m:status", turn.opt("menu.status")),
        ("m:timetable", turn.opt("menu.timetable")),
        ("m:results", turn.opt("menu.results")),
        ("m:question", turn.opt("menu.question")),
        ("m:ticket", turn.opt("menu.ticket")),
        ("human", turn.opt("menu.human")),
    ]


async def _menu(turn: Turn, greet: bool = True) -> None:
    """FR-CC-CV-06: at most 6 options."""
    turn.say("menu", options=_menu_options(turn))


async def _menu_choice(turn: Turn, choice: str) -> None:
    match choice:
        case "status":
            turn.say(
                "status.choose",
                options=[
                    ("i:check_balance", turn.opt("opt.fees")),
                    ("i:funding_status", turn.opt("opt.funding")),
                    ("i:stipend_status", turn.opt("opt.stipend")),
                    ("i:registration_status", turn.opt("opt.registration")),
                ],
            )
        case "timetable":
            turn.say(
                "status.choose",
                options=[
                    ("i:timetable", turn.opt("opt.timetable")),
                    ("i:exam_timetable", turn.opt("opt.exams")),
                    ("i:important_dates_personal", turn.opt("opt.dates")),
                ],
            )
        case "results":
            await run_intent(turn, "results", confidence=1.0)
        case "question":
            turn.say("ask_question")
        case "ticket":
            await run_intent(turn, "ticket_status", confidence=1.0)
        case _:
            await _menu(turn)


def _intent_title(turn: Turn, intent: str) -> str | None:
    key = {
        "check_balance": "opt.fees",
        "funding_status": "opt.funding",
        "stipend_status": "opt.stipend",
        "registration_status": "opt.registration",
        "timetable": "opt.timetable",
        "exam_timetable": "opt.exams",
        "important_dates": "opt.dates",
        "results": "menu.results",
        "ticket_status": "menu.ticket",
        "talk_to_human": "menu.human",
        "faq": "menu.question",
    }.get(intent)
    return turn.opt(key) if key else None


async def _set_language(turn: Turn, lang: str) -> None:
    turn.conv.language = lang
    if turn.conv.student_id:
        await consent.set_language(turn.session, turn.conv.student_id, lang)
    turn.say("language_set")
    await _menu(turn)


# ------------------------------------------------------------------------------------------------ identity link flow


async def _start_link(turn: Turn, pending_intent: str | None) -> None:
    if turn.conv.channel == "pwa":  # PWA sessions are verified at sign-in; reaching here means the token was not
        turn.say("refuse_other")
        return
    turn.ctx.update(flow="link", step="number", pending_intent=pending_intent, slots={})
    await _start_flow_run(turn, "link_identity", "number")
    turn.say("link.need")


def _enc(v: str) -> str:
    return base64.b64encode(deps().cipher.encrypt(v, "flow_slot")).decode()


def _dec(v: str) -> str:
    return deps().cipher.decrypt(base64.b64decode(v), "flow_slot") or ""


def parse_dob(text: str) -> dt.date | None:
    m = DATE_RE.match(text)
    try:
        if m:
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        m = DATE_DMY_RE.match(text)
        if m:
            return dt.date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        return None
    return None


async def _link_flow(turn: Turn, text: str) -> None:
    s = turn.session
    step = turn.ctx.get("step")
    slots = turn.ctx.setdefault("slots", {})
    if step == "number":
        number = re.sub(r"\s", "", text)
        pattern = str(await params.get(s, "student_number.pattern"))
        if not re.match(pattern, number):
            turn.say("link.number_invalid")
            return
        slots["sn"] = _enc(number)
        turn.ctx["step"] = "dob"
        await _flow_step(turn, "dob")
        turn.say("link.dob")
        return
    if step == "dob":
        dob = parse_dob(text)
        if dob is None or not dt.date(1940, 1, 1) <= dob <= clock.today_sast():
            turn.say("link.dob_invalid")
            return
        try:
            started = await identity.start_challenge(
                s,
                student_number=_dec(slots["sn"]),
                dob=dob,
                purpose="link",
                source=f"addr:{turn.conv.address_hash.hex() if turn.conv.address_hash else turn.conv.id}",
                request_channel=turn.conv.channel,
                link_channel=turn.conv.channel,
                link_e164=turn.msg.address,
            )
        except ValidationFailed:
            turn.ctx["step"] = "number"
            turn.say("link.number_invalid")
            return
        except OtpRateLimited:
            await _end_flow(s, turn.ctx, "failed")
            _clear_flow(turn.ctx)
            turn.say("link.rate_limited", options=[("human", turn.opt("offer_human"))])
            return
        slots.pop("sn", None)
        slots["challenge_id"] = str(started.challenge_id)
        turn.ctx["step"] = "code"
        await _flow_step(turn, "code")
        turn.say("link.code_sent", ending=started.sent_to_ending, minutes=max(1, started.expires_in_seconds // 60))
        return
    if step == "code":
        code = re.sub(r"\D", "", text)
        try:
            outcome = await identity.verify_challenge(s, uuid.UUID(slots["challenge_id"]), code)
        except OtpInvalid as exc:
            remaining = int(exc.extra.get("attempts_remaining", 0))
            if remaining <= 0:
                await _end_flow(s, turn.ctx, "failed")
                _clear_flow(turn.ctx)
                turn.say("link.locked", options=[("human", turn.opt("offer_human"))])
            else:
                turn.say("link.code_invalid", remaining=remaining)
            return
        except OtpRateLimited:
            await _end_flow(s, turn.ctx, "failed")
            _clear_flow(turn.ctx)
            turn.say("link.locked", options=[("human", turn.opt("offer_human"))])
            return
        except Conflict:
            await _end_flow(s, turn.ctx, "failed")
            _clear_flow(turn.ctx)
            turn.say("link.conflict")
            await handover(turn, "registration", reason="identity_conflict")
            return
        from concierge.shared.models import ChannelIdentity

        ident = await s.get(ChannelIdentity, outcome.identity_id) if outcome.identity_id else None
        turn.conv.student_id, turn.conv.identity_id = outcome.student_id, outcome.identity_id
        profile = await deps().students.get(s, outcome.student_id)
        if profile:
            turn.conv.campus_id = profile.campus_id
        await consent.get_prefs(s, outcome.student_id, default_language=turn.lang)
        turn.vs = await identity.verified_for_identity(s, ident)
        pending = turn.ctx.get("pending_intent")
        await _end_flow(s, turn.ctx, "completed")
        _clear_flow(turn.ctx)
        turn.say("link.done")
        if pending and turn.vs is not None:
            await run_intent(turn, pending, confidence=1.0)
        else:
            await _menu(turn)


# ------------------------------------------------------------------------------------------------ other flows


async def _contact_flow(turn: Turn, text: str) -> None:
    """FR-CC-SD-08: a contact change request becomes a ticket; nothing changes until staff approve."""
    assert turn.vs is not None
    value = text.strip()[:200]
    t_ = await ticketing.create(
        turn.session,
        ticketing.NewTicket(
            source="handover",
            category="registration",
            subcategory="contact_update",
            subject="Contact details update request",
            body=f"Requested new contact detail: {value}",
            student_id=turn.vs.student_id,
            conversation_id=turn.conv.id,
            language=turn.lang,
            campus_id=turn.vs.campus_id,
        ),
        _actor(turn),
    )
    await _end_flow(turn.session, turn.ctx, "completed")
    _clear_flow(turn.ctx)
    turn.say("update_contact_done", ref=t_.ref)


async def _rate_flow(turn: Turn, text: str) -> bool:
    m = re.match(r"^\s*([1-5])\s*$", text) or (re.match(r"^rate:([1-5])$", turn.msg.reply_id or ""))
    ticket_id = turn.ctx.get("ticket_id")
    _clear_flow(turn.ctx)
    if not m or not ticket_id or not turn.conv.student_id:
        return False
    try:
        await ticketing.rate(turn.session, turn.conv.student_id, uuid.UUID(ticket_id), int(m[1]), None)
    except Exception as exc:  # a closed or foreign ticket must not break the conversation
        log.info("rating not stored: %s", type(exc).__name__)
    turn.say("rated")
    return True


async def _ticket_status(turn: Turn) -> None:
    assert turn.vs is not None
    from concierge.modules.ticketing import domain as tdomain

    rows = (
        (
            await turn.session.execute(
                select(Ticket)
                .where(Ticket.student_id == turn.vs.student_id, Ticket.status.in_(tuple(tdomain.OPEN_STATES)))
                .order_by(Ticket.created_at.desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    turn.say(
        "tickets",
        tickets=[{"ref": r.ref, "subject": r.subject, "status": r.status} for r in rows],
        options=[("human", turn.opt("offer_human")), ("menu", turn.opt("offer_menu"))],
    )


async def _start_flow_run(turn: Turn, code: str, step: str) -> None:
    fr = FlowRun(
        id=new_id(), session_id=turn.sess.id, flow_code=code, status="active", slots={}, started_at=clock.now(), current_step=step
    )
    turn.session.add(fr)
    turn.ctx["flow_run_id"] = str(fr.id)


async def _flow_step(turn: Turn, step: str) -> None:
    if fid := turn.ctx.get("flow_run_id"):
        fr = await turn.session.get(FlowRun, uuid.UUID(fid))
        if fr:
            fr.current_step = step


async def _end_flow(session: AsyncSession, ctx: dict[str, Any], status: str) -> None:
    if fid := ctx.get("flow_run_id"):
        fr = await session.get(FlowRun, uuid.UUID(fid))
        if fr and fr.status == "active":
            fr.status, fr.finished_at = status, clock.now()


def _clear_flow(ctx: dict[str, Any]) -> None:
    for k in ("flow", "step", "slots", "pending_intent", "flow_run_id", "ticket_id"):
        ctx.pop(k, None)


# ------------------------------------------------------------------------------------------------ handover


def _category_hint(turn: Turn) -> str:
    return turn.ctx.get("category_hint") or INTENT_CATEGORY.get(turn.ctx.get("last_intent", ""), "other")


async def handover(turn: Turn, category: str, *, priority: str = "normal", reason: str, welfare: bool = False) -> Ticket:
    """FR-CC-CV-10 / 4.5: create (or reuse) a ticket with a summary, put the conversation in the queue and tell the
    student the reference and expected wait or next opening time."""
    s = turn.session
    student_id = turn.conv.student_id if turn.vs else None
    if student_id and not welfare:
        dup = await ticketing.find_open_duplicate(s, student_id, category)
        if dup is not None:
            await _attach_conversation(turn, dup)
            if turn.msg.text.strip():
                await ticketing.student_message(
                    s, student_id, dup.id, turn.msg.text, turn.msg.message_id, channel=turn.conv.channel
                )
            turn.say("handover_dup", ref=dup.ref)
            return dup
    lines = await _recent_lines(turn, 20, redacted=True)
    summary = await deps().ai.summarise(lines) if lines else None
    subject = {
        "requested": "Student asked to talk to someone",
        "frustration": "Student is frustrated",
        "not_understood": "Bot could not understand the request",
        "abuse": "Abusive conversation",
        "complaint": "Complaint",
        "welfare": "URGENT welfare concern",
        "identity_conflict": "Number linked to another student",
        "offered": "Student asked for follow-up",
    }.get(reason, "Conversation handover")
    profile = await deps().students.get(s, student_id) if student_id else None
    tk = await ticketing.create(
        s,
        ticketing.NewTicket(
            source="handover",
            category=category,
            subject=subject,
            body=turn.msg.text[:4000],
            student_id=student_id,
            conversation_id=turn.conv.id,
            priority=priority,
            language=turn.lang,
            welfare=welfare,
            campus_id=profile.campus_id if profile else turn.conv.campus_id,
            programme_id=profile.programme_id if profile else None,
            summary=summary,
        ),
        _actor(turn),
    )
    await _attach_conversation(turn, tk)
    turn.sess.ended_at, turn.sess.end_reason = clock.now(), "handover"
    turn.sess.context = {**turn.ctx, "handover_ticket": str(tk.id)}
    await _end_flow(s, turn.ctx, "cancelled")
    if welfare:
        return tk
    est = await ticketing.wait_estimate(s, tk.queue_id)
    turn.say(
        "handover",
        ref=tk.ref,
        open=est.get("open") and est.get("minutes") is not None,
        minutes=est.get("minutes"),
        next_open=est.get("next_open"),
    )
    return tk


async def _attach_conversation(turn: Turn, tk: Ticket) -> None:
    turn.conv.ticket_id = tk.id
    turn.conv.state = "with_agent" if tk.assignee_id else "waiting_agent"
    turn.conv.assigned_agent_id = tk.assignee_id
    if tk.conversation_id is None:
        tk.conversation_id = turn.conv.id
    await realtime.publish("desk", "conversation.waiting", conversation_id=turn.conv.id, ticket_id=tk.id)


async def _welfare(turn: Turn, text: str) -> None:
    """FR-CC-CV-07 / J-05: high-priority ticket, supervisors and on-call notified, urgent contacts shown at once."""
    s = turn.session
    await _log_intent(turn, "welfare", 1.0, redact(text).text, "handover")
    if turn.conv.ticket_id and turn.conv.state in ("waiting_agent", "with_agent"):
        tk = await s.get(Ticket, turn.conv.ticket_id)
        assert tk is not None
        tk.priority, tk.welfare_flag = "urgent", True
        await ticketing.notify_supervisors(s, tk, "welfare")
    else:
        tk = await handover(turn, "wellbeing", priority="urgent", reason="welfare", welfare=True)
    oncall = str(await params.get(s, "welfare.oncall_contact"))
    turn.say("welfare", oncall=oncall, ref=tk.ref)


async def _forward_to_ticket(turn: Turn, text: str) -> None:
    s = turn.session
    tk = await s.get(Ticket, turn.conv.ticket_id)
    if tk is None or tk.status == "closed":
        turn.conv.state, turn.conv.ticket_id = "bot", None
        await _dispatch(turn)
        return
    if safety.assess(text).welfare:
        await _welfare(turn, text)
        return
    body = text or "[attachment]"
    if tk.student_id and tk.student_id == turn.conv.student_id:
        await ticketing.student_message(s, tk.student_id, tk.id, body, turn.msg.message_id, channel=turn.conv.channel)
    else:  # an unverified handover: the ticket has no student, the message is still recorded on it
        s.add(
            TicketMessage(
                id=new_id(),
                ticket_id=tk.id,
                author_type="student",
                visibility="public",
                body_enc=deps().cipher.encrypt(body[:4000], "ticket"),
                channel=turn.conv.channel,
                message_id=turn.msg.message_id,
            )
        )
        await realtime.publish(f"ticket:{tk.id}", "message", ticket_id=tk.id, visibility="public")
    if turn.conv.state == "waiting_agent" and await deps().kv.set_if_absent(f"conv:waiting-ack:{turn.conv.id}", "1", 600):
        turn.say("handover_waiting", ref=tk.ref)


# ------------------------------------------------------------------------------------------------ helpers


def _actor(turn: Turn) -> Actor:
    if turn.conv.student_id and turn.vs:
        return Actor(turn.conv.student_id, "student", "student")
    return Actor(None, "anonymous")


async def _known_names(turn: Turn) -> list[str]:
    if not turn.vs:
        return []
    p = await deps().students.get(turn.session, turn.vs.student_id)
    return [p.first_name, p.last_name] if p else []


async def _recent_lines(turn: Turn, n: int, redacted: bool) -> list[str]:
    rows = (
        (
            await turn.session.execute(
                select(Message).where(Message.conversation_id == turn.conv.id).order_by(Message.sent_at.desc()).limit(n)
            )
        )
        .scalars()
        .all()
    )
    names = await _known_names(turn) if redacted else []
    out = []
    for m in reversed(rows):
        body = deps().cipher.decrypt(m.body_enc, "message") if m.body_enc else ""
        if redacted:
            body = redact(body or "", names).text
        out.append(f"{'student' if m.direction == 'in' else m.sender_type}: {body}")
    return out


async def _log_intent(
    turn: Turn, intent: str, confidence: float, redacted_text: str, route: str, model_version: str = "rules"
) -> None:
    if turn.route is not None:
        return
    turn.route = route
    turn.session.add(
        IntentLog(
            id=new_id(),
            message_id=turn.msg.message_id,
            intent=intent[:60],
            confidence=round(min(max(confidence, 0.0), 0.999), 3),
            redacted_text=redacted_text[:1000],
            model_version=model_version,
            route=route,
        )
    )


__all__ = ["SYSTEM", "Inbound", "Turn", "answer_question", "handle", "handover", "lock_conversation", "parse_dob"]
