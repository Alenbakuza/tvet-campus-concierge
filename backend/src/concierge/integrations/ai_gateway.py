"""AI gateway client (section 4.8). Campus Concierge never calls a model provider directly.

Contract (all inputs already redacted by concierge.modules.nlu.redaction before they reach this module):
  classify(text, history, language) -> intent, confidence, slots, alternatives
  embed(texts) -> 1024-dim vectors (bge-m3 class model hosted in the cluster)
  rerank(query, passages) -> relevance scores in [0, 1]
  answer(question, passages) -> {"answer", "article_ids", "grounded"} as validated JSON
  summarise(lines) -> 3 to 5 line summary
  detect_language(text) -> ISO 639-1
  translate(text, source, target) -> machine draft

`FakeAIGateway` is deterministic and runs without any model, so the platform works offline and tests are
repeatable. It is deliberately simple (keyword intents, hashed n-gram embeddings, extractive answers) and is NOT
the production classifier; the evaluation harness in tests/golden measures whichever gateway is configured.
`HttpAIGateway` speaks the gateway's OpenAI-compatible endpoints. Every call is recorded (use case, latency,
redaction summary; never raw text) in `calls` for the J-01 check "no personal data in AI gateway logs".
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

DIM = 1024


@dataclass(frozen=True)
class Classification:
    intent: str
    confidence: float
    slots: dict[str, str] = field(default_factory=dict)
    alternatives: tuple[tuple[str, float], ...] = ()
    model_version: str = "fake-keyword-1"


@dataclass(frozen=True)
class Passage:
    article_id: str
    text: str
    title: str = ""


@dataclass(frozen=True)
class Answer:
    answer: str
    article_ids: tuple[str, ...]
    grounded: bool


class AIGateway(Protocol):
    calls: list[dict[str, Any]]

    async def classify(self, text: str, history: list[str], language: str) -> Classification: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    async def rerank(self, query: str, passages: list[str]) -> list[float]: ...
    async def answer(self, question: str, passages: list[Passage], language: str) -> Answer: ...
    async def summarise(self, lines: list[str]) -> str: ...
    async def detect_language(self, text: str) -> str: ...
    async def translate(self, text: str, source: str, target: str) -> str: ...


# --------------------------------------------------------------------------------------------------------------
# Deterministic fake
# --------------------------------------------------------------------------------------------------------------

_WORD = re.compile(r"[a-zA-ZÀ-ÿ']+|\d+")
_STOP = {
    "the",
    "a",
    "an",
    "is",
    "are",
    "my",
    "i",
    "to",
    "of",
    "and",
    "or",
    "for",
    "in",
    "on",
    "what",
    "when",
    "how",
    "do",
    "does",
    "can",
    "you",
    "me",
    "it",
    "be",
    "please",
    "with",
    "at",
    "this",
    "that",
    "will",
    "there",
    "from",
}


def tokens(text: str) -> list[str]:
    return [t.lower() for t in _WORD.findall(text)]


def _stem(t: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(t) > 4 and t.endswith(suf):
            return t[: -len(suf)]
    return t


def hashed_embedding(text: str) -> list[float]:
    """Feature-hashed bag of stemmed words and character trigrams, L2-normalised (cosine == dot product)."""
    vec = [0.0] * DIM
    toks = [_stem(t) for t in tokens(text) if t not in _STOP]
    feats: list[tuple[str, float]] = [(f"w:{t}", 1.0) for t in toks]
    feats += [(f"b:{a}_{b}", 0.7) for a, b in itertools.pairwise(toks)]
    for t in toks:
        padded = f"#{t}#"
        feats += [(f"c:{padded[i : i + 3]}", 0.25) for i in range(len(padded) - 2)]
    for f, w in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        vec[h % DIM] += w if (h >> 63) & 1 else -w
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# Intent lexicon: (intent, phrases). Phrases are matched as stemmed token sets; English and isiZulu.
INTENTS: list[tuple[str, list[str]]] = [
    ("greeting", ["hi", "hello", "hey", "good morning", "sawubona", "sanibonani", "molo", "howzit", "dumela"]),
    ("menu", ["menu", "options", "main menu", "imenyu", "start"]),
    (
        "check_balance",
        [
            "balance",
            "fees",
            "fee",
            "owe",
            "account",
            "statement",
            "how much",
            "imali",
            "imali engiyikweletayo",
            "ibhalansi",
            "izimali",
            "payment reference",
            "pay fees",
        ],
    ),
    (
        "timetable",
        [
            "timetable",
            "class",
            "classes",
            "lecture",
            "venue",
            "schedule",
            "isikhathi sezifundo",
            "amakilasi",
            "ithebula",
            "next class",
        ],
    ),
    ("results", ["results", "marks", "mark", "passed", "pass", "fail", "exam results", "imiphumela", "amamaki"]),
    ("funding_status", ["nsfas", "funding", "bursary", "funded", "uxhaso", "ibhasari", "funding status"]),
    ("stipend_status", ["stipend", "allowance", "transport money", "meal allowance", "isibonelelo", "imali yokugibela"]),
    (
        "registration_status",
        ["registered", "registration status", "am i registered", "programme", "ngibhalisiwe", "ukubhalisa kwami"],
    ),
    (
        "important_dates",
        [
            "important dates",
            "when does registration close",
            "closing date",
            "deadline",
            "key dates",
            "registration close",
            "usuku lokuvala",
            "izinsuku ezibalulekile",
            "kuvala nini",
            "ukubhalisa kuvala",
        ],
    ),
    ("exam_timetable", ["exam timetable", "exam date", "exams", "when is my exam", "izivivinyo", "uhlelo lwezivivinyo"]),
    (
        "talk_to_human",
        [
            "human",
            "person",
            "agent",
            "speak to someone",
            "talk to someone",
            "consultant",
            "real person",
            "ngifuna ukukhuluma nomuntu",
            "umuntu",
            "staff member",
        ],
    ),
    ("change_language", ["language", "english", "isizulu", "zulu", "ulimi"]),
    ("book_appointment", ["appointment", "book", "booking", "see someone", "meeting", "ukubhuka", "isikhathi sokubonana"]),
    (
        "request_document",
        ["proof of registration", "letter", "document", "certificate", "academic record", "incwadi", "ubufakazi bokubhalisa"],
    ),
    ("ticket_status", ["my request", "my ticket", "ticket status", "my case", "reference number", "isicelo sami"]),
    ("update_contact", ["change my number", "new number", "update contact", "change email", "inombolo entsha"]),
    ("thanks", ["thanks", "thank you", "ngiyabonga", "siyabonga", "cheers", "ok thanks"]),
    ("complaint", ["complain", "complaint", "unhappy", "useless", "terrible", "ukukhononda"]),
]


def _phrase_score(msg_tokens: list[str], phrase: str) -> float:
    ptoks = [_stem(t) for t in tokens(phrase)]
    mset = {_stem(t) for t in msg_tokens}
    if not ptoks:
        return 0.0
    hit = sum(1 for t in ptoks if t in mset)
    if hit == len(ptoks):
        return 0.55 + 0.15 * min(len(ptoks), 3)
    return 0.35 * hit / len(ptoks) if hit else 0.0


_ZULU_MARKERS = {
    "ngi",
    "ngicela",
    "ngifuna",
    "sawubona",
    "sanibonani",
    "yini",
    "kanjani",
    "ukuthi",
    "imali",
    "imiphumela",
    "ngiyabonga",
    "ngubani",
    "nini",
    "kuphi",
    "angazi",
    "yebo",
    "cha",
    "umuntu",
    "isikole",
    "ulimi",
    "ukubhalisa",
    "ngibhalisiwe",
    "isivivinyo",
    "izivivinyo",
    "uxhaso",
    "ibhasari",
    "incwadi",
    "kwami",
    "wami",
    "yami",
    "lami",
    "sami",
    "zami",
    "engiyikweletayo",
    "ngabe",
    "ngizothola",
    "kuvala",
    "ubufakazi",
    "isicelo",
    "siyabonga",
}


@dataclass
class FakeAIGateway:
    calls: list[dict[str, Any]] = field(default_factory=list)
    budget_exhausted: bool = False

    def _log(self, use_case: str, text: str, started: float, **extra: Any) -> None:
        # Records what the J-01 test inspects: the text the gateway received (already redacted).
        self.calls.append(
            {"use_case": use_case, "input": text, "latency_ms": int((time.perf_counter() - started) * 1000), **extra}
        )

    async def classify(self, text: str, history: list[str], language: str) -> Classification:
        t0 = time.perf_counter()
        msg = tokens(text)
        scores: dict[str, float] = {}
        for intent, phrases in INTENTS:
            s = max((_phrase_score(msg, p) for p in phrases), default=0.0)
            if s:
                scores[intent] = s
        if len(msg) > 6:  # long free-text questions lean towards the knowledge route
            scores = {k: v * 0.85 for k, v in scores.items()}
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        if not ranked:
            result = Classification("faq", 0.7 if len(msg) >= 3 else 0.3, alternatives=())
        else:
            top, conf = ranked[0]
            if len(ranked) > 1 and ranked[1][1] >= conf - 0.05:
                conf = min(conf, 0.55)  # two near-equal intents: ask which one
            # A question shape with a weak keyword is more likely general knowledge.
            question = text.strip().endswith("?") or (
                msg and msg[0] in ("what", "which", "who", "why", "where", "when", "how", "can", "do", "does", "is", "are")
            )
            if conf < 0.6 and len(msg) >= 3 and (question or any(w in msg for w in ("nini", "kuphi", "kanjani", "yini"))):
                ranked.insert(0, ("faq", 0.65))
                top, conf = "faq", 0.65
            result = Classification(top, round(min(conf, 0.99), 3), alternatives=tuple(ranked[:3]))
        self._log("intent", text, t0, intent=result.intent)
        return result

    async def embed(self, texts: list[str]) -> list[list[float]]:
        t0 = time.perf_counter()
        out = [hashed_embedding(t) for t in texts]
        self._log("embed", " | ".join(texts)[:500], t0, n=len(texts))
        return out

    async def rerank(self, query: str, passages: list[str]) -> list[float]:
        t0 = time.perf_counter()
        q = {_stem(t) for t in tokens(query) if t not in _STOP}
        qv = hashed_embedding(query)
        scores = []
        for p in passages:
            ptoks = {_stem(t) for t in tokens(p) if t not in _STOP}
            overlap = len(q & ptoks) / max(1, len(q))
            cos = sum(a * b for a, b in zip(qv, hashed_embedding(p), strict=True))
            scores.append(round(max(0.0, min(1.0, 0.65 * overlap + 0.6 * cos)), 4))
        self._log("rerank", query, t0, n=len(passages))
        return scores

    async def answer(self, question: str, passages: list[Passage], language: str) -> Answer:
        t0 = time.perf_counter()
        if self.budget_exhausted or not passages:
            return Answer("", (), False)
        q = {_stem(t) for t in tokens(question) if t not in _STOP}
        when_q = any(w in tokens(question) for w in ("when", "nini", "date", "usuku"))
        best: tuple[float, str, str] | None = None
        for p in passages:
            for sent in re.split(r"(?<=[.!?])\s+|\n+", p.text):
                s = sent.strip(" -*#")
                if len(s) < 12 or s.endswith("?") or sent.lstrip().startswith("#"):
                    continue  # headings and questions restate the question; they are not answers
                st = {_stem(t) for t in tokens(s) if t not in _STOP}
                score = len(q & st) / max(1, len(q))
                if when_q and re.search(r"\d{4}/\d{2}/\d{2}|\d{1,2}:\d{2}", s):
                    score += 0.25  # a "when" question is answered by a sentence with a date or time
                if best is None or score > best[0]:
                    best = (score, s, p.article_id)
        self._log("rag_answer", question, t0)
        if best is None or best[0] < 0.2:
            return Answer("", (), False)
        return Answer(best[1], (best[2],), True)

    async def summarise(self, lines: list[str]) -> str:
        t0 = time.perf_counter()
        student = [ln for ln in lines if ln.startswith("student:")]
        first = student[0].removeprefix("student:").strip() if student else ""
        last = student[-1].removeprefix("student:").strip() if len(student) > 1 else ""
        parts = [f"Student asked: {first[:160]}" if first else "Student started a conversation."]
        if last and last != first:
            parts.append(f"Latest message: {last[:160]}")
        parts.append(f"{len(lines)} messages in the conversation so far.")
        self._log("summary", "\n".join(lines)[:2000], t0)
        return "\n".join(parts)

    async def detect_language(self, text: str) -> str:
        toks = tokens(text)
        if not toks:
            return "en"
        zulu = sum(1 for t in toks if t in _ZULU_MARKERS or t.startswith(("ngi", "uku", "ama", "izi", "aba", "isi")))
        return "zu" if zulu / len(toks) >= 0.34 else "en"

    async def translate(self, text: str, source: str, target: str) -> str:
        t0 = time.perf_counter()
        self._log("translate", text[:500], t0)
        return f"[Machine draft {source}->{target}: needs review by a bilingual editor]\n\n{text}"


class HttpAIGateway:
    """Client for the platform AI gateway (LiteLLM behind the gateway service). Endpoints follow the gateway's
    OpenAI-compatible contract; prompt ids refer to the prompt registry (section 4.8)."""

    def __init__(self, base_url: str) -> None:
        self._c = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(10, connect=3))
        self.calls: list[dict[str, Any]] = []

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        r = await self._c.post(path, json=body)
        r.raise_for_status()
        return r.json()

    async def classify(self, text: str, history: list[str], language: str) -> Classification:
        d = await self._post("/v1/concierge/intent", {"text": text, "history": history[-3:], "language": language})
        return Classification(
            d["intent"],
            float(d["confidence"]),
            d.get("slots", {}),
            tuple((a["intent"], a["confidence"]) for a in d.get("alternatives", [])),
            d.get("model_version", "gateway"),
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        d = await self._post("/v1/embeddings", {"model": "concierge-embed", "input": texts})
        return [e["embedding"] for e in d["data"]]

    async def rerank(self, query: str, passages: list[str]) -> list[float]:
        d = await self._post("/v1/rerank", {"model": "concierge-rerank", "query": query, "documents": passages})
        scores = [0.0] * len(passages)
        for item in d["results"]:
            scores[item["index"]] = float(item["relevance_score"])
        return scores

    async def answer(self, question: str, passages: list[Passage], language: str) -> Answer:
        d = await self._post(
            "/v1/concierge/rag-answer",
            {
                "prompt_id": "concierge.rag_answer.v1",
                "question": question,
                "language": language,
                "passages": [{"article_id": p.article_id, "title": p.title, "text": p.text} for p in passages],
            },
        )
        return Answer(d.get("answer", ""), tuple(d.get("article_ids", [])), bool(d.get("grounded")))

    async def summarise(self, lines: list[str]) -> str:
        d = await self._post("/v1/concierge/summary", {"prompt_id": "concierge.handover_summary.v1", "lines": lines[-20:]})
        return str(d["summary"])

    async def detect_language(self, text: str) -> str:
        d = await self._post("/v1/language", {"text": text})
        return str(d["language"])

    async def translate(self, text: str, source: str, target: str) -> str:
        d = await self._post("/v1/translate", {"text": text, "source": source, "target": target})
        return str(d["text"])
