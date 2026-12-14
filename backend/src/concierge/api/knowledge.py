"""Knowledge base endpoints: student/agent search and reading, and the editorial workflow (FR-CC-KB-01..08)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from concierge.api.common import JSON, AnyP, StaffP, ok, uow
from concierge.modules.knowledge import service as knowledge
from concierge.shared import jobs
from concierge.shared.authz import Resource, authorize
from concierge.shared.errors import NotFound
from concierge.shared.models import (
    Article,
    ArticleTranslation,
    ArticleVersion,
    BotFeedback,
    Message,
    UnansweredQuestion,
)

router = APIRouter(tags=["knowledge"])


def _res(a: Article | None = None) -> Resource:
    return Resource("concierge:article", str(a.id) if a else None, {"created_by": a.created_by} if a else {})


@router.get("/knowledge/articles")
async def search(p: AnyP, q: str = "", language: Literal["en", "zu"] = "en", category: str | None = None) -> JSON:
    """Hybrid search of published articles (student view, and agents in the console: FR-CC-KB-08)."""
    await authorize(p, "read_published", _res())
    audience = ("student", "both") if p.is_student else ("student", "staff", "both")
    async with uow(p) as s:
        if q.strip():
            hits = await knowledge.search(s, q.strip()[:300], language=language, audience=audience, limit=10)
            return ok(
                {
                    "items": [
                        {
                            "article_id": h.article_id,
                            "slug": h.slug,
                            "title": h.title,
                            "snippet": h.text[:300],
                            "score": round(h.score, 3),
                            "language": h.language,
                        }
                        for h in hits
                    ]
                }
            )
        stmt = (
            select(Article.id, Article.slug, ArticleVersion.title, Article.category, Article.kind)
            .join(ArticleVersion, ArticleVersion.id == Article.published_version_id)
            .where(Article.status.in_(("published", "approved")), Article.audience.in_(audience))
        )
        if category:
            stmt = stmt.where(Article.category == category)
        rows = (await s.execute(stmt.order_by(Article.view_count.desc()).limit(50))).all()
        return ok({"items": [{"article_id": i, "slug": sl, "title": t, "category": c, "kind": k} for i, sl, t, c, k in rows]})


@router.get("/knowledge/articles/{slug}")
async def read_article(slug: str, p: AnyP, language: Literal["en", "zu"] = "en") -> JSON:
    await authorize(p, "read_published", _res())
    async with uow(p) as s:
        return ok(await knowledge.get_published(s, slug, language))


# ------------------------------------------------------------------------------------------------ editorial


class ArticleIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    body_md: str = Field(min_length=1, max_length=20000)
    category: str = Field(min_length=2, max_length=60)
    department: str = Field(min_length=2, max_length=100)
    owner_id: uuid.UUID
    review_by: dt.date
    audience: Literal["student", "staff", "both"] = "student"
    kind: Literal["article", "faq", "guide"] = "article"
    expires_on: dt.date | None = None
    campus_ids: list[uuid.UUID] | None = None
    programme_ids: list[uuid.UUID] | None = None
    tags: list[str] | None = None
    change_note: str | None = Field(default=None, max_length=500)
    variant_of: uuid.UUID | None = None

    def input(self) -> knowledge.ArticleInput:
        return knowledge.ArticleInput(**self.model_dump())


async def _article_view(s: Any, a: Article) -> dict[str, Any]:
    vid = a.draft_version_id or a.published_version_id
    v = await s.get(ArticleVersion, vid) if vid else None
    versions = (
        await s.execute(
            select(
                ArticleVersion.id,
                ArticleVersion.version,
                ArticleVersion.published_at,
                ArticleVersion.approved_at,
                ArticleVersion.change_note,
            )
            .where(ArticleVersion.article_id == a.id)
            .order_by(ArticleVersion.version.desc())
        )
    ).all()
    translations = (
        (
            await s.execute(
                select(ArticleTranslation.language, ArticleTranslation.reviewed_by, ArticleTranslation.method).where(
                    ArticleTranslation.article_version_id == a.published_version_id
                )
            )
        ).all()
        if a.published_version_id
        else []
    )
    return {
        "id": a.id,
        "slug": a.slug,
        "status": a.status,
        "category": a.category,
        "department": a.department,
        "audience": a.audience,
        "kind": a.kind,
        "owner_id": a.owner_id,
        "review_by": a.review_by,
        "expires_on": a.expires_on,
        "campus_ids": a.campus_ids,
        "programme_ids": a.programme_ids,
        "tags": a.tags,
        "variant_of": a.variant_of,
        "scheduled_publish_at": a.scheduled_publish_at,
        "row_version": a.row_version,
        "title": v.title if v else None,
        "body_md": v.body_md if v else None,
        "review_comment": v.review_comment if v else None,
        "author_id": v.author_id if v else None,
        "versions": [
            {"id": i, "version": n, "published_at": pa, "approved_at": aa, "change_note": cn} for i, n, pa, aa, cn in versions
        ],
        "translations": [{"language": lg, "approved": rb is not None, "method": md} for lg, rb, md in translations],
        "counts": {"views": a.view_count, "helpful": a.helpful_count, "unhelpful": a.unhelpful_count},
    }


@router.get("/admin/articles")
async def admin_list(p: StaffP, status: str | None = None, q: str | None = None) -> JSON:
    await authorize(p, "read", _res())
    async with uow(p) as s:
        vid = func.coalesce(Article.draft_version_id, Article.published_version_id)
        stmt = select(Article, ArticleVersion.title).join(ArticleVersion, ArticleVersion.id == vid)
        if status:
            stmt = stmt.where(Article.status.in_(status.split(",")))
        if q:
            stmt = stmt.where(ArticleVersion.title.ilike(f"%{q}%"))
        rows = (await s.execute(stmt.order_by(Article.updated_at.desc()).limit(200))).all()
        today = dt.date.today()
        return ok(
            {
                "items": [
                    {
                        "id": a.id,
                        "slug": a.slug,
                        "title": t,
                        "status": a.status,
                        "category": a.category,
                        "review_by": a.review_by,
                        "owner_id": a.owner_id,
                        "review_state": "overdue"
                        if a.review_by < today
                        else ("due_soon" if (a.review_by - today).days <= 14 else "ok"),
                    }
                    for a, t in rows
                ]
            }
        )


@router.get("/admin/articles/{article_id}")
async def admin_get(article_id: uuid.UUID, p: StaffP) -> JSON:
    await authorize(p, "read", _res())
    async with uow(p) as s:
        a = await s.get(Article, article_id)
        if a is None:
            raise NotFound()
        return ok(await _article_view(s, a))


@router.post("/admin/articles", status_code=201)
async def admin_create(body: ArticleIn, p: StaffP) -> JSON:
    await authorize(p, "create", _res())
    async with uow(p) as s:
        a = await knowledge.create(s, p, body.input())
        await s.flush()
        return ok(await _article_view(s, a), 201)


@router.put("/admin/articles/{article_id}")
async def admin_update(
    article_id: uuid.UUID, body: ArticleIn, p: StaffP, if_match: Annotated[str | None, Header()] = None
) -> JSON:
    await authorize(p, "update", _res())
    version = int(if_match.strip('"W/')) if if_match and if_match.strip('"W/').isdigit() else None
    async with uow(p) as s:
        a = await knowledge.update(s, p, article_id, body.input(), version)
        await s.flush()
        return ok(await _article_view(s, a), headers={"ETag": f'"{a.row_version}"'})


async def _workflow(article_id: uuid.UUID, p: StaffP, action: str) -> Article:
    async with uow(p) as s:
        a = await s.get(Article, article_id)
        if a is None:
            raise NotFound()
        v = await s.get(ArticleVersion, a.draft_version_id or a.published_version_id)
        await authorize(p, action, Resource("concierge:article", str(a.id), {"author_id": v.author_id if v else None}))
    return a


@router.post("/admin/articles/{article_id}/submit")
async def admin_submit(article_id: uuid.UUID, p: StaffP) -> JSON:
    await _workflow(article_id, p, "submit")
    async with uow(p) as s:
        a = await knowledge.submit(s, p, article_id)
        return ok({"id": a.id, "status": a.status})


class RejectIn(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)


@router.post("/admin/articles/{article_id}/reject")
async def admin_reject(article_id: uuid.UUID, body: RejectIn, p: StaffP) -> JSON:
    await _workflow(article_id, p, "reject")
    async with uow(p) as s:
        a = await knowledge.reject(s, p, article_id, body.comment)
        return ok({"id": a.id, "status": a.status})


@router.post("/admin/articles/{article_id}/approve")
async def admin_approve(article_id: uuid.UUID, p: StaffP) -> JSON:
    await _workflow(article_id, p, "approve")
    async with uow(p) as s:
        a = await knowledge.approve(s, p, article_id)
        return ok({"id": a.id, "status": a.status})


class PublishIn(BaseModel):
    at: dt.datetime | None = None


@router.post("/admin/articles/{article_id}/publish")
async def admin_publish(article_id: uuid.UUID, p: StaffP, body: PublishIn | None = None) -> JSON:
    await _workflow(article_id, p, "publish")
    async with uow(p) as s:
        a, warnings = await knowledge.publish(s, p, article_id, body.at if body else None)
        status, scheduled = a.status, a.scheduled_publish_at
    if status == "published":
        await jobs.enqueue("embed_article", {"article_id": str(article_id)})
    return ok({"id": article_id, "status": status, "scheduled_publish_at": scheduled, "similar": warnings})


@router.post("/admin/articles/{article_id}/retire")
async def admin_retire(article_id: uuid.UUID, p: StaffP) -> JSON:
    await _workflow(article_id, p, "retire")
    async with uow(p) as s:
        a = await knowledge.retire(s, p, article_id)
        return ok({"id": a.id, "status": a.status})


class TranslationIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body_md: str | None = Field(default=None, max_length=20000)
    machine_draft: bool = False
    approve: bool = False


@router.post("/admin/articles/{article_id}/translations/{language}")
async def admin_translation(article_id: uuid.UUID, language: Literal["zu"], body: TranslationIn, p: StaffP) -> JSON:
    await authorize(p, "translate", _res())
    async with uow(p) as s:
        tr = await knowledge.save_translation(
            s, p, article_id, language, body.title, body.body_md, machine_draft=body.machine_draft, approve=body.approve
        )
        approved = tr.reviewed_by is not None
    return ok({"language": language, "approved": approved, "method": tr.method, "title": tr.title, "body_md": tr.body_md})


@router.get("/admin/knowledge/gaps")
async def gaps(p: StaffP, days: int = 30) -> JSON:
    """FR-CC-KB-07: unanswered and low-rated questions, grouped by wording, with example text."""
    await authorize(p, "read_gaps", _res())
    async with uow(p) as s:
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=max(1, min(days, 180)))
        rows = (
            (
                await s.execute(
                    select(UnansweredQuestion)
                    .where(UnansweredQuestion.asked_at >= since, UnansweredQuestion.is_sandbox.is_(False))
                    .order_by(UnansweredQuestion.asked_at.desc())
                    .limit(2000)
                )
            )
            .scalars()
            .all()
        )
        clusters: dict[str, dict[str, Any]] = {}
        for r in rows:
            words = sorted({w for w in r.redacted_text.lower().split() if len(w) > 3 and not w.startswith("[")})[:4]
            key = " ".join(words) or r.redacted_text.lower()[:40]
            c = clusters.setdefault(key, {"topic": key, "count": 0, "examples": [], "languages": set(), "best_score": 0.0})
            c["count"] += 1
            c["languages"].add(r.language or "en")
            c["best_score"] = max(c["best_score"], float(r.best_score or 0))
            if len(c["examples"]) < 3:
                c["examples"].append(r.redacted_text)
        low = (
            await s.execute(
                select(func.count())
                .select_from(BotFeedback)
                .join(Message, Message.id == BotFeedback.message_id)
                .where(BotFeedback.helpful.is_(False), BotFeedback.created_at >= since)
            )
        ).scalar_one()
        items = sorted(clusters.values(), key=lambda c: -c["count"])[:100]
        for c in items:
            c["languages"] = sorted(c["languages"])
        return ok({"items": items, "unhelpful_answers": low, "since": since})


class TestIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    language: Literal["en", "zu"] = "en"


@router.post("/admin/knowledge/test")
async def test(body: TestIn, p: StaffP) -> JSON:
    """Ask the knowledge base as the bot would (sandbox: not logged as student traffic)."""
    await authorize(p, "test", _res())
    from concierge.container import deps
    from concierge.integrations.ai_gateway import Passage
    from concierge.shared.params import params

    async with uow(p) as s:
        min_score = float(await params.get(s, "rag.score_min"))
        hits = await knowledge.search(s, body.question, language=body.language)
        passing = [h for h in hits if h.score >= min_score]
        ans = (
            await deps().ai.answer(
                body.question, [Passage(str(h.article_id), h.text, h.title) for h in passing[:3]], body.language
            )
            if passing
            else None
        )
        return ok(
            {
                "threshold": min_score,
                "answered": bool(ans and ans.grounded),
                "answer": ans.answer if ans else None,
                "cited": list(ans.article_ids) if ans else [],
                "candidates": [
                    {
                        "article_id": h.article_id,
                        "title": h.title,
                        "score": round(h.score, 3),
                        "passes": h.score >= min_score,
                        "snippet": h.text[:200],
                    }
                    for h in hits
                ],
            }
        )
