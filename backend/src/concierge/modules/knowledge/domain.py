"""Knowledge article lifecycle (section 4.6, FR-CC-KB-01..06, ADR-CC-04). Pure domain rules."""

from __future__ import annotations

import datetime as dt
import re

from concierge.shared.errors import ArticleNotApproved, StateConflict

TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "submit"): "in_review",
    ("in_review", "reject"): "draft",
    ("in_review", "approve"): "approved",
    ("approved", "publish"): "published",
    ("published", "edit"): "draft",
    ("published", "expire"): "expired",
    ("expired", "reapprove"): "published",
    ("expired", "edit"): "draft",
    ("published", "retire"): "retired",
    ("expired", "retire"): "retired",
    ("draft", "edit"): "draft",
    ("approved", "edit"): "draft",
}


def next_status(current: str, action: str) -> str:
    try:
        return TRANSITIONS[(current, action)]
    except KeyError as exc:
        raise StateConflict(f"An article that is {current.replace('_', ' ')} cannot be {action}ed") from exc


def check_submittable(owner_id: object, review_by: dt.date | None, audience: str | None, today: dt.date) -> None:
    """FR-CC-KB-01: owner and review date are required; C-02: review date at most 12 months ahead."""
    missing = [n for n, v in (("owner", owner_id), ("review date", review_by), ("audience", audience)) if not v]
    if missing:
        raise ArticleNotApproved(f"Add the {', '.join(missing)} before submitting")
    assert review_by is not None
    if review_by > today + dt.timedelta(days=366):
        raise ArticleNotApproved("The review date must be within 12 months")


def check_approver(author_id: object, approver_id: object) -> None:
    if str(author_id) == str(approver_id):
        raise ArticleNotApproved("The approver must be a different person from the author")


def is_live(status: str, published_version_id: object, review_by: dt.date, today: dt.date, grace_days: int) -> bool:
    """Only the published version is used for answers, and not past review date plus grace (FR-CC-KB-03)."""
    if published_version_id is None or status in ("expired", "retired"):
        return False
    return today <= review_by + dt.timedelta(days=grace_days)


def review_state(review_by: dt.date, today: dt.date, grace_days: int) -> str:
    if today > review_by + dt.timedelta(days=grace_days):
        return "expired"
    if today > review_by:
        return "overdue"
    if today >= review_by - dt.timedelta(days=14):
        return "due_soon"
    return "ok"


def chunk_markdown(title: str, body: str, max_chars: int = 700) -> list[str]:
    """Split by headings and paragraphs into passages under max_chars, each prefixed with the title for context."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n|(?=^#{1,3} )", body, flags=re.M) if b and b.strip()]
    chunks: list[str] = []
    cur = ""
    for b in blocks:
        b = re.sub(r"^#{1,3}\s*", "", b)
        if len(cur) + len(b) + 1 > max_chars and cur:
            chunks.append(cur.strip())
            cur = ""
        while len(b) > max_chars:
            cut = b.rfind(". ", 0, max_chars)
            cut = cut + 1 if cut > 100 else max_chars
            chunks.append(b[:cut].strip())
            b = b[cut:].strip()
        cur += ("\n" if cur else "") + b
    if cur.strip():
        chunks.append(cur.strip())
    return [f"{title}\n{c}" for c in chunks] or [title]


def slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return s[:80] or "article"
