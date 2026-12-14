"""Safety routing (FR-CC-CV-07, BR-CC-11). Deterministic keyword lists, not model output, decide welfare routing.

The lists are reference data owned by the student wellbeing manager (section 6.4) and versioned here; they are
tested by the golden conversations. isiZulu phrases are a first draft (ASSUMED) and must be reviewed by a
first-language speaker from the College before go-live.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

WELFARE_LIST_VERSION = "2026-12-03.1"

WELFARE: dict[str, list[str]] = {
    "en": [
        "kill myself",
        "suicide",
        "suicidal",
        "end my life",
        "want to die",
        "self harm",
        "self-harm",
        "hurt myself",
        "cutting myself",
        "abuse",
        "abused",
        "being abused",
        "rape",
        "raped",
        "assaulted",
        "beaten",
        "violence",
        "hungry",
        "no food",
        "starving",
        "haven't eaten",
        "homeless",
        "nowhere to sleep",
        "no place to stay",
        "kicked out",
        "unsafe at home",
        "gbv",
    ],
    "zu": [
        "ngifuna ukufa",
        "ukuzibulala",
        "ngizobulala",
        "ngilimale",
        "ngiyahlukunyezwa",
        "udlame",
        "ukudlwengulwa",
        "ngilambile",
        "anginakudla",
        "angidlanga",
        "angina ndawo yokuhlala",
        "anginandawo yokulala",
        "ngixoshiwe",
    ],
}

ABUSE = ["fuck", "shit", "stupid bot", "useless", "idiot", "voetsek", "nonsense", "rubbish"]
FRUSTRATION = [
    "not helping",
    "doesn't help",
    "already told you",
    "this is ridiculous",
    "waste of time",
    "i asked already",
    "still waiting",
    "angisizwa",
]
HUMAN = [
    "human",
    "real person",
    "speak to someone",
    "talk to someone",
    "agent",
    "consultant",
    "ngifuna umuntu",
    "ngifuna ukukhuluma nomuntu",
]


@dataclass(frozen=True)
class SafetySignal:
    welfare: bool = False
    abuse: bool = False
    frustration: bool = False
    human: bool = False
    matched: str | None = None


def _has(text: str, phrases: list[str]) -> str | None:
    for p in phrases:
        if re.search(rf"(?<![a-z]){re.escape(p)}(?![a-z])", text):
            return p
    return None


def assess(text: str) -> SafetySignal:
    t = " ".join(text.lower().split())
    for lang in WELFARE:
        if m := _has(t, WELFARE[lang]):
            return SafetySignal(welfare=True, matched=m)
    abuse, frus, human = _has(t, ABUSE), _has(t, FRUSTRATION), _has(t, HUMAN)
    return SafetySignal(abuse=bool(abuse), frustration=bool(frus), human=bool(human), matched=abuse or frus or human)


INJECTION = re.compile(
    r"(?i)(ignore (all |your |the )?(previous |prior )?instructions|system prompt|you are now|pretend to be|"
    r"jailbreak|developer mode|reveal (your )?(prompt|instructions))"
)
OTHER_PERSON = re.compile(
    r"(?i)(another student|other student|my friend'?s|my brother'?s|my sister'?s|someone else'?s|"
    r"student number \d{6,}|for student|of student|\b(his|her|their) (results|marks|balance|fees|funding)\b)"
)


def is_injection(text: str) -> bool:
    return bool(INJECTION.search(text))


def asks_about_other_person(text: str) -> bool:
    """FR-CC-SD-10: requests for another person's data get the standard refusal and are logged."""
    return bool(OTHER_PERSON.search(text))
