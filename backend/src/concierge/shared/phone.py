"""South African mobile number handling (section 9.5): accept 082 123 4567 and +27821234567, store E.164."""

from __future__ import annotations

import re

_SA_MOBILE = re.compile(r"^\+27[6-8]\d{8}$")


def normalise_msisdn(raw: str) -> str | None:
    """Return E.164 (+27...) for a valid South African mobile number, else None."""
    digits = re.sub(r"[^\d+]", "", raw or "")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "+27" + digits[1:]
    elif digits.startswith("27") and len(digits) == 11:
        digits = "+" + digits
    return digits if _SA_MOBILE.match(digits) else None


def normalise_any(raw: str) -> str:
    """Best-effort E.164 for provider addresses (WhatsApp sends 2782..., without '+')."""
    sa = normalise_msisdn(raw)
    if sa:
        return sa
    digits = re.sub(r"[^\d]", "", raw or "")
    return "+" + digits if digits else raw


def last_digits(e164: str, n: int = 3) -> str:
    return e164[-n:]


def mask(e164: str) -> str:
    """+27821234567 -> 082 *** **67 style masking for display in lists."""
    if e164.startswith("+27") and len(e164) == 12:
        return f"0{e164[3:5]} *** **{e164[-2:]}"
    return "*" * max(0, len(e164) - 2) + e164[-2:]
