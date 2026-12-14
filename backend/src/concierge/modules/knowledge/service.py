"""Knowledge application service: governed articles, versions, translations, chunks and hybrid retrieval.

Retrieval (section 6.5, 8.4): the top 20 vector matches (pgvector HNSW, cosine) are merged with the top 20
full-text matches over live chunks in the requested language and campus, then reranked by the AI gateway and cut
at the relevance threshold rag.score_min [0.62]. Only the published version of a live article is ever searched.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from concierge.container import deps
from concierge.modules.knowledge import domain
from concierge.shared import clock
from concierge.shared.aftercommit import after_commit
from concierge.shared.audit import Actor
from concierge.shared.auth import Principal
from concierge.shared.errors import NotFound, PreconditionFailed, ValidationFailed, field_error
from concierge.shared.ids import new_id
from concierge.shared.models import Article, ArticleChunk, ArticleTranslation, ArticleVersion
from concierge.shared.params import DEFAULTS, params

DEFAULTS.setdefault("knowledge.review_grace_days", 14)  # ASSUMED: matches the "overdue > 14 days" measure (2.2)


def _actor(p: Principal) -> Actor:
    return Actor(p.id, "staff", p.primary_role)


@dataclass(frozen=True)
class ArticleInput:
    title: str
    body_md: str
    category: str
    department: str
    owner_id: uuid.UUID
    review_by: dt.date
    audience: str = "student"
    kind: str = "article"
    expires_on: dt.date | None = None
    campus_ids: list[uuid.UUID] | None = None
    programme_ids: list[uuid.UUID] | None = None
    tags: list[str] | None = None
    change_note: str | None = None
    variant_of: uuid.UUID | None = None


async def _get(session: AsyncSession, article_id: uuid.UUID, for_update: bool = False) -> Article:
    q = select(Article).where(Article.id == article_id)
    if for_update:
        q = q.with_for_update()
    a = (await session.execute(q)).scalar_one_or_none()
    if a is None:
        raise NotFound()
    return a


async def _working_version(session: AsyncSession, a: Article) -> ArticleVersion:
    vid = a.draft_version_id or a.published_version_id
    v = await session.get(ArticleVersion, vid) if vid else None
    if v is None:
        raise NotFound()
    return v


async def create(session: AsyncSession, actor: Principal, data: ArticleInput) -> Article:
    if len(data.body_md) > 20000 or not data.title.strip():
        raise ValidationFailed(errors=[field_error("body_md", "OUT_OF_RANGE", "Use a title and at most 20,000 characters")])
    slug = domain.slugify(data.title)
    if (await session.execute(select(Article.id).where(Article.slug == slug))).first():
        slug = f"{slug}-{str(new_id())[-6:]}"
    a = Article(
        id=new_id(),
        slug=slug,
        category=data.category,
        audience=data.audience,
        owner_id=data.owner_id,
        department=data.department,
        campus_ids=data.campus_ids,
        programme_ids=data.programme_ids,
        tags=data.tags or [],
        kind=data.kind,
        review_by=data.review_by,
        expires_on=data.expires_on,
        variant_of=data.variant_of,
        status="draft",
        created_by=actor.id,
        updated_by=actor.id,
    )
    session.add(a)
    await session.flush()
    v = ArticleVersion(
        id=new_id(),
        article_id=a.id,
        version=1,
        title=data.title.strip(),
        body_md=data.body_md,
        change_note=data.change_note,
        author_id=actor.id,
        created_by=actor.id,
    )
    session.add(v)
    await session.flush()
    a.draft_version_id = v.id
    return a


async def update(
    session: AsyncSession, actor: Principal, article_id: uuid.UUID, data: ArticleInput, if_match: int | None
) -> Article:
    """PUT /admin/articles/{id}: update the draft, or start a new version when the article is published."""
    a = await _get(session, article_id, for_update=True)
    if if_match is not None and a.row_version != if_match:
        raise PreconditionFailed()
    if a.status in ("in_review",):
        a.status = "draft"  # editing pulls it back out of review
    elif a.status != "draft":
        a.status = domain.next_status(a.status, "edit")
    if a.draft_version_id is None:
        latest = (
            await session.execute(select(func.max(ArticleVersion.version)).where(ArticleVersion.article_id == a.id))
        ).scalar_one()
        v = ArticleVersion(
            id=new_id(),
            article_id=a.id,
            version=int(latest or 0) + 1,
            title=data.title.strip(),
            body_md=data.body_md,
            change_note=data.change_note,
            author_id=actor.id,
            created_by=actor.id,
        )
        session.add(v)
        await session.flush()
        a.draft_version_id = v.id
    else:
        v = await _working_version(session, a)
        v.title, v.body_md, v.change_note = data.title.strip(), data.body_md, data.change_note
        v.author_id = actor.id
    a.category, a.department, a.owner_id, a.audience = data.category, data.department, data.owner_id, data.audience
    a.review_by, a.expires_on, a.kind = data.review_by, data.expires_on, data.kind
    a.campus_ids, a.programme_ids, a.tags = data.campus_ids, data.programme_ids, data.tags or []
    a.updated_by = actor.id
    return a


async def submit(session: AsyncSession, actor: Principal, article_id: uuid.UUID) -> Article:
    a = await _get(session, article_id, for_update=True)
    domain.check_submittable(a.owner_id, a.review_by, a.audience, clock.today_sast())
    a.status = domain.next_status(a.status, "submit")
    a.updated_by = actor.id
    return a


async def reject(session: AsyncSession, actor: Principal, article_id: uuid.UUID, comment: str) -> Article:
    if not comment.strip():
        raise ValidationFailed(errors=[field_error("comment", "REQUIRED", "Say what needs to change")])
    a = await _get(session, article_id, for_update=True)
    a.status = domain.next_status(a.status, "reject")
    v = await _working_version(session, a)
    v.review_comment = comment.strip()[:2000]
    return a


async def approve(session: AsyncSession, actor: Principal, article_id: uuid.UUID) -> Article:
    a = await _get(session, article_id, for_update=True)
    v = await _working_version(session, a)
    domain.check_approver(v.author_id, actor.id)
    if a.status == "expired":
        a.status = domain.next_status(a.status, "reapprove")
        await deps().audit.write(
            session,
            actor=_actor(actor),
            action="article.approved",
            resource_kind="article",
            resource_id=a.id,
            detail={"version": v.version, "reapproved": True},
        )
        return a
    a.status = domain.next_status(a.status, "approve")
    v.approved_by, v.approved_at = actor.id, clock.now()
    await deps().audit.write(
        session,
        actor=_actor(actor),
        action="article.approved",
        resource_kind="article",
        resource_id=a.id,
        detail={"version": v.version},
    )
    return a


async def publish(
    session: AsyncSession, actor: Principal, article_id: uuid.UUID, at: dt.datetime | None = None
) -> tuple[Article, list[dict[str, Any]]]:
    a = await _get(session, article_id, for_update=True)
    if a.status != "approved":
        domain.next_status(a.status, "publish")  # raises STATE_CONFLICT
    if at and at > clock.now():
        a.scheduled_publish_at = at
        return a, []
    v = await _working_version(session, a)
    a.status = domain.next_status(a.status, "publish")
    v.published_at = clock.now()
    a.published_version_id, a.draft_version_id, a.scheduled_publish_at = v.id, None, None
    await deps().audit.write(
        session,
        actor=_actor(actor),
        action="article.published",
        resource_kind="article",
        resource_id=a.id,
        detail={"version": v.version},
    )
    warnings = await similar_articles(session, a.id, f"{v.title}\n{v.body_md}")
    await session.flush()
    # Chunks and embeddings are generated by the embed_article job, which the caller enqueues after commit.
    return a, warnings


async def retire(session: AsyncSession, actor: Principal, article_id: uuid.UUID) -> Article:
    a = await _get(session, article_id, for_update=True)
    a.status = domain.next_status(a.status, "retire")
    await session.execute(delete(ArticleChunk).where(ArticleChunk.article_id == a.id))
    await deps().audit.write(session, actor=_actor(actor), action="article.retired", resource_kind="article", resource_id=a.id)
    return a


async def similar_articles(session: AsyncSession, article_id: uuid.UUID, content: str) -> list[dict[str, Any]]:
    """C-02: warn when another live article is more than 80 percent similar."""
    [vec] = await deps().ai.embed([content[:4000]])
    rows = (
        await session.execute(
            select(Article.id, Article.slug, func.min(ArticleChunk.embedding.cosine_distance(vec)).label("d"))
            .join(ArticleChunk, ArticleChunk.article_id == Article.id)
            .where(Article.id != article_id, Article.status == "published")
            .group_by(Article.id, Article.slug)
            .order_by(text("d"))
            .limit(3)
        )
    ).all()
    return [{"article_id": r.id, "slug": r.slug, "similarity": round(1 - float(r.d), 3)} for r in rows if 1 - float(r.d) > 0.8]


async def save_translation(
    session: AsyncSession,
    actor: Principal,
    article_id: uuid.UUID,
    language: str,
    title: str | None,
    body_md: str | None,
    machine_draft: bool = False,
    approve: bool = False,
) -> ArticleTranslation:
    """FR-CC-KB-05: machine translation is a draft that a bilingual editor approves."""
    if language not in ("zu", "af", "xh", "st"):
        raise ValidationFailed(errors=[field_error("language", "UNSUPPORTED", "Choose a supported language")])
    a = await _get(session, article_id)
    v = await _working_version(session, a)
    if machine_draft:
        title = await deps().ai.translate(v.title, "en", language)
        body_md = await deps().ai.translate(v.body_md, "en", language)
    if not title or not body_md:
        raise ValidationFailed(errors=[field_error("body_md", "REQUIRED", "Add the translated title and text")])
    tr = (
        await session.execute(
            select(ArticleTranslation).where(
                ArticleTranslation.article_version_id == v.id, ArticleTranslation.language == language
            )
        )
    ).scalar_one_or_none()
    if tr is None:
        tr = ArticleTranslation(
            id=new_id(),
            article_version_id=v.id,
            language=language,
            title=title,
            body_md=body_md,
            method="machine_draft" if machine_draft else "human",
            created_by=actor.id,
        )
        session.add(tr)
    else:
        tr.title, tr.body_md = title, body_md
        tr.method = "machine_draft" if machine_draft else "human"
        tr.reviewed_by = tr.reviewed_at = None
    if approve and not machine_draft:
        tr.reviewed_by, tr.reviewed_at = actor.id, clock.now()
    await session.flush()
    if approve and a.published_version_id == v.id:
        after_commit(session, "embed_article", {"article_id": str(a.id)})
    return tr


async def embed_article(session: AsyncSession, article_id: uuid.UUID) -> int:
    """Chunk and embed the published version in every approved language; replaces chunks atomically."""
    a = await _get(session, article_id)
    if a.published_version_id is None:
        return 0
    v = await session.get(ArticleVersion, a.published_version_id)
    assert v is not None
    texts: list[tuple[str, str]] = [("en", c) for c in domain.chunk_markdown(v.title, v.body_md)]
    trs = (
        (
            await session.execute(
                select(ArticleTranslation).where(
                    ArticleTranslation.article_version_id == v.id, ArticleTranslation.reviewed_by.is_not(None)
                )
            )
        )
        .scalars()
        .all()
    )
    for tr in trs:
        texts += [(tr.language, c) for c in domain.chunk_markdown(tr.title, tr.body_md)]
    vectors = await deps().ai.embed([t for _, t in texts])
    await session.execute(delete(ArticleChunk).where(ArticleChunk.article_id == a.id))
    for pos, ((lang, chunk), vec) in enumerate(zip(texts, vectors, strict=True)):
        session.add(
            ArticleChunk(
                id=new_id(), article_version_id=v.id, article_id=a.id, language=lang, position=pos, text_=chunk, embedding=vec
            )
        )
    return len(texts)


@dataclass(frozen=True)
class Hit:
    article_id: uuid.UUID
    slug: str
    title: str
    text: str
    language: str
    score: float


def _live_filters(today: dt.date, grace: int, audience: tuple[str, ...]) -> list[Any]:
    return [
        Article.published_version_id == ArticleChunk.article_version_id,
        Article.status.not_in(("expired", "retired")),
        Article.review_by + grace >= today,
        Article.audience.in_(audience),
        or_(Article.expires_on.is_(None), Article.expires_on >= today),
    ]


async def search(
    session: AsyncSession,
    query: str,
    *,
    language: str = "en",
    campus_id: uuid.UUID | None = None,
    audience: tuple[str, ...] = ("student", "both"),
    rerank: bool = True,
    limit: int | None = None,
) -> list[Hit]:
    """Hybrid retrieval. Returns hits with reranked scores, best first, above nothing (callers apply thresholds)."""
    n = int(await params.get(session, "rag.candidates"))
    grace = int(await params.get(session, "knowledge.review_grace_days"))
    today = clock.today_sast()
    [qvec] = await deps().ai.embed([query])
    campus_filter = (
        or_(Article.campus_ids.is_(None), Article.campus_ids == [], Article.campus_ids.any(campus_id))
        if campus_id
        else or_(Article.campus_ids.is_(None), Article.campus_ids == [])
    )
    base = (
        select(
            ArticleChunk.id,
            ArticleChunk.article_id,
            ArticleChunk.text_.label("text"),
            ArticleChunk.language,
            Article.slug,
            Article.variant_of,
            Article.campus_ids,
        )
        .join(Article, Article.id == ArticleChunk.article_id)
        .where(ArticleChunk.language == language, campus_filter, *_live_filters(today, grace, audience))
    )
    vec_rows = (await session.execute(base.order_by(ArticleChunk.embedding.cosine_distance(qvec)).limit(n))).all()
    cfg = "english" if language == "en" else "simple"
    tsq = func.websearch_to_tsquery(text(f"'{cfg}'::regconfig"), query)
    or_query = func.to_tsquery(
        text(f"'{cfg}'::regconfig"),
        func.array_to_string(func.tsvector_to_array(func.to_tsvector(text(f"'{cfg}'::regconfig"), query)), " | "),
    )
    fts_rows = (
        await session.execute(
            base.where(or_(ArticleChunk.tsv.op("@@")(tsq), ArticleChunk.tsv.op("@@")(or_query)))
            .order_by(func.ts_rank_cd(ArticleChunk.tsv, or_query).desc())
            .limit(n)
        )
    ).all()
    merged: dict[uuid.UUID, Any] = {}
    for r in [*vec_rows, *fts_rows]:
        merged.setdefault(r.id, r)
    cands = list(merged.values())
    # FR-CC-KB-06: when a campus variant exists for this campus, drop the general article it varies.
    varied = {r.variant_of for r in cands if r.variant_of and campus_id and r.campus_ids and campus_id in r.campus_ids}
    cands = [r for r in cands if r.article_id not in varied]
    if not cands:
        return []
    titles = dict(
        (
            await session.execute(
                select(Article.id, ArticleVersion.title)
                .join(ArticleVersion, ArticleVersion.id == Article.published_version_id)
                .where(Article.id.in_({r.article_id for r in cands}))
            )
        ).all()
    )
    scores = await deps().ai.rerank(query, [r.text for r in cands]) if rerank else [1.0] * len(cands)
    hits = [
        Hit(r.article_id, r.slug, titles.get(r.article_id, r.slug), r.text, r.language, s)
        for r, s in zip(cands, scores, strict=True)
    ]
    hits.sort(key=lambda h: -h.score)
    # One passage per article in the top results keeps citations distinct.
    seen: set[uuid.UUID] = set()
    out: list[Hit] = []
    for h in hits:
        if h.article_id in seen:
            continue
        seen.add(h.article_id)
        out.append(h)
    return out[: limit or int(await params.get(session, "rag.top_k"))]


async def has_language(session: AsyncSession, language: str) -> bool:
    return (await session.execute(select(ArticleChunk.id).where(ArticleChunk.language == language).limit(1))).first() is not None


async def get_published(session: AsyncSession, slug: str, language: str) -> dict[str, Any]:
    """GET /knowledge/articles/{slug}: published content in the requested language, falling back to English."""
    grace = int(await params.get(session, "knowledge.review_grace_days"))
    a = (await session.execute(select(Article).where(Article.slug == slug))).scalar_one_or_none()
    if a is None or not domain.is_live(a.status, a.published_version_id, a.review_by, clock.today_sast(), grace):
        raise NotFound()
    v = await session.get(ArticleVersion, a.published_version_id)
    assert v is not None
    title, body, lang = v.title, v.body_md, "en"
    if language != "en":
        tr = (
            await session.execute(
                select(ArticleTranslation).where(
                    ArticleTranslation.article_version_id == v.id,
                    ArticleTranslation.language == language,
                    ArticleTranslation.reviewed_by.is_not(None),
                )
            )
        ).scalar_one_or_none()
        if tr:
            title, body, lang = tr.title, tr.body_md, language
    a.view_count += 1
    return {
        "id": a.id,
        "slug": a.slug,
        "title": title,
        "body_md": body,
        "language": lang,
        "category": a.category,
        "kind": a.kind,
        "version": v.version,
        "published_at": v.published_at,
        "review_by": a.review_by,
    }


async def review_sweep(session: AsyncSession) -> dict[str, int]:
    """Daily 06:00: reminders for reviews due in 14 days; expire live articles after the grace period."""
    grace = int(await params.get(session, "knowledge.review_grace_days"))
    today = clock.today_sast()
    rows = (await session.execute(select(Article).where(Article.status == "published"))).scalars().all()
    expired = due = 0
    for a in rows:
        state = domain.review_state(a.review_by, today, grace)
        if state == "expired":
            a.status = "expired"
            expired += 1
            await deps().audit.write(
                session,
                actor=Actor(None, "system", "system"),
                action="article.expired",
                resource_kind="article",
                resource_id=a.id,
            )
        elif state in ("due_soon", "overdue"):
            due += 1
    return {"expired": expired, "due": due}
