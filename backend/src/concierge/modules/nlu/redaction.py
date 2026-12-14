"""Redaction before any AI call (ADR-07, section 4.8 "Redaction").

South African recognisers: 13-digit ID numbers (Luhn and date checked), mobile numbers (+27 / 0 formats),
student numbers, bank account numbers, email addresses, and the known names of the verified student. Values are
replaced with reversible tokens ([ID_1], [PHONE_1] ...); the mapping never leaves this process, so detokenisation
happens only inside Concierge. The platform gateway applies Presidio as a second layer.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

_ID13 = re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})(\d{7})(?!\d)")
_PHONE = re.compile(r"(?<![\d+])(?:\+?27|0)\s?[6-8]\d(?:[\s-]?\d){7}(?!\d)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BANK = re.compile(r"(?i)(?:acc(?:ount)?(?:\s*(?:no|number|#))?[:\s]*)(\d[\d\s-]{5,18}\d)")
_DIGITS = re.compile(r"(?<!\d)\d{6,16}(?!\d)")


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def is_sa_id(candidate: str) -> bool:
    if len(candidate) != 13 or not candidate.isdigit() or not luhn_ok(candidate):
        return False
    yy, mm, dd = int(candidate[:2]), int(candidate[2:4]), int(candidate[4:6])
    for century in (1900, 2000):
        try:
            dt.date(century + yy, mm, dd)
            return True
        except ValueError:
            continue
    return False


@dataclass
class Redacted:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)

    @property
    def summary(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for token in self.mapping:
            kind = token.strip("[]").rsplit("_", 1)[0]
            out[kind] = out.get(kind, 0) + 1
        return out

    def restore(self, text: str) -> str:
        for token, value in self.mapping.items():
            text = text.replace(token, value)
        return text


def redact(text: str, known_names: list[str] | None = None) -> Redacted:
    out = Redacted(text)
    counters: dict[str, int] = {}

    def token(kind: str, value: str) -> str:
        for t, v in out.mapping.items():
            if v == value and t.startswith(f"[{kind}_"):
                return t
        counters[kind] = counters.get(kind, 0) + 1
        t = f"[{kind}_{counters[kind]}]"
        out.mapping[t] = value
        return t

    s = text
    s = _EMAIL.sub(lambda m: token("EMAIL", m.group(0)), s)
    s = _ID13.sub(lambda m: token("ID", m.group(0)) if is_sa_id(m.group(0)) else m.group(0), s)
    s = _PHONE.sub(lambda m: token("PHONE", m.group(0)), s)
    s = _BANK.sub(lambda m: m.group(0).replace(m.group(1), token("ACCOUNT", m.group(1))), s)
    # Remaining long digit runs are treated as student or reference numbers.
    s = _DIGITS.sub(lambda m: token("NUMBER", m.group(0)), s)
    for name in sorted({n for n in (known_names or []) if n and len(n) >= 2}, key=len, reverse=True):
        s = re.sub(rf"(?i)\b{re.escape(name)}\b", lambda m: token("NAME", m.group(0)), s)
    out.text = s
    return out
