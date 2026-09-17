"""Querying the posting list.

The filters here are the ones that decide whether a list of 26,000 postings is
usable or noise. Sponsorship and cycle are first-class rather than afterthoughts:
showing an operator roles they are not eligible for, or roles for a cycle that
already started, wastes the scarcest resource in a job search, which is
attention.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Select, Text, func, or_, select
from sqlalchemy import cast as sa_cast
from sqlalchemy import false as sa_false
from sqlalchemy.dialects.postgresql import ARRAY as PgArray
from sqlalchemy.orm import Session, selectinload

from ..core.models import Company, Posting, PostingSource, Season, SourceHealth
from ..ingest.seasons import Cycle, applyable_cycles
from . import geo
from .ghost import assess
from .schemas import (
    BriefFactOut,
    CycleCount,
    EligibilityOut,
    GhostAssessmentOut,
    GhostSignalOut,
    PostingBriefOut,
    PostingDetail,
    PostingSummary,
    SourceSighting,
)


@dataclass(slots=True)
class PostingFilters:
    """Everything the Discover view can filter on."""

    seasons: list[Season] = field(default_factory=list)
    term_years: list[int] = field(default_factory=list)
    employment_types: list[str] = field(default_factory=list)
    role_families: list[str] = field(default_factory=list)
    sponsorship: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    search: str | None = None

    active_only: bool = True
    remote_only: bool = False
    with_description_only: bool = False
    # Unresolved-term rows are shown by default. They are real postings; hiding
    # them would trade a visible gap for an invisible one.
    include_unknown_term: bool = True
    applyable_only: bool = True
    posted_within_days: int | None = None
    # When Lighthouse first saw the row, not when the employer posted it. The
    # run-over-run diff behind alerts is a question about our own record --
    # `posted_at` is often missing and often wrong, and a posting that appeared
    # on a new feed today is new to the operator whatever date it carries.
    first_seen_after: datetime | None = None
    # "Within 200 miles of Austin, TX". A state box cannot ask this: Round Rock
    # and San Antonio are the same search, and Houston is four hours away in the
    # same state. Both must be set for the filter to apply.
    near: str | None = None
    within_miles: int | None = None

    limit: int = 50
    offset: int = 0


def _term_label(posting: Posting) -> str | None:
    if posting.season is None or posting.term_year is None:
        return None
    return f"{posting.season.value.capitalize()} {posting.term_year}"


def _age_days(posting: Posting, today: date) -> int | None:
    if posting.posted_at is None:
        return None
    return max(0, (today - posting.posted_at.astimezone(UTC).date()).days)


def _cycle_predicate(cycles: list[Cycle]):
    """SQL matching any of the given (season, year) pairs."""
    return or_(*[(Posting.season == c.season) & (Posting.term_year == c.year) for c in cycles])


def _radius_labels(session: Session, origin: str, miles: int) -> list[str]:
    """The location labels in the table that sit within ``miles`` of ``origin``.

    Resolved against the labels actually present rather than a list of expected
    spellings, so "San Francisco" and "San Francisco, CA" both count. Unknown
    labels are excluded: a radius is a claim about distance, and a posting whose
    location cannot be read has no distance to check.
    """
    labels = session.scalars(
        select(func.distinct(func.unnest(Posting.location_labels)))
    ).all()
    return geo.labels_within(origin, miles, labels)


def _apply_filters(
    stmt: Select, filters: PostingFilters, today: date, *, session: Session | None = None
) -> Select:
    if filters.active_only:
        stmt = stmt.where(Posting.is_active.is_(True))
    if filters.remote_only:
        stmt = stmt.where(Posting.is_remote.is_(True))
    if filters.with_description_only:
        stmt = stmt.where(Posting.description_available.is_(True))

    if filters.seasons:
        stmt = stmt.where(Posting.season.in_(filters.seasons))
    if filters.term_years:
        stmt = stmt.where(Posting.term_year.in_(filters.term_years))
    elif filters.applyable_only:
        # Restrict to cycles that have not started. Unresolved-term rows are
        # kept when requested, since we cannot prove they are stale.
        cycles = applyable_cycles(today)
        predicate = _cycle_predicate(cycles)
        if filters.include_unknown_term:
            predicate = or_(predicate, Posting.season.is_(None))
        stmt = stmt.where(predicate)

    if not filters.include_unknown_term:
        stmt = stmt.where(Posting.season.isnot(None))

    if filters.employment_types:
        stmt = stmt.where(Posting.employment_type.in_(filters.employment_types))
    if filters.role_families:
        stmt = stmt.where(Posting.role_family.in_(filters.role_families))
    if filters.sponsorship:
        stmt = stmt.where(Posting.sponsorship.in_(filters.sponsorship))

    if filters.states:
        upper = [s.upper() for s in filters.states]
        stmt = stmt.where(
            or_(
                *[Posting.location_labels.any(f"%, {state}") for state in upper],
                *[Posting.locations.contains([{"state": state}]) for state in upper],
            )
        )

    if filters.posted_within_days is not None:
        cutoff = datetime.now(UTC) - timedelta(days=filters.posted_within_days)
        stmt = stmt.where(Posting.posted_at >= cutoff)

    if filters.first_seen_after is not None:
        stmt = stmt.where(Posting.first_seen_at > filters.first_seen_after)

    if session is not None and filters.near and filters.within_miles:
        near = _radius_labels(session, filters.near, filters.within_miles)
        # No resolvable label within range means no posting qualifies. Saying so
        # with an impossible clause is honest; widening to everything would be a
        # filter that silently stopped filtering.
        # `&&` (array overlap) with an explicit cast: the column is a generic
        # ARRAY, whose comparator has no overlap() -- that lives on the
        # PostgreSQL type.
        stmt = stmt.where(
            Posting.location_labels.op("&&")(sa_cast(near, PgArray(Text)))
            if near
            else sa_false()
        )

    if filters.search:
        pattern = f"%{filters.search.strip()}%"
        stmt = stmt.where(or_(Posting.title.ilike(pattern), Company.name.ilike(pattern)))

    return stmt


def list_postings(
    session: Session, filters: PostingFilters, today: date | None = None
) -> tuple[list[PostingSummary], int]:
    """Return a page of postings and the total matching the filters."""
    today = today or datetime.now(UTC).date()

    base = select(Posting).join(Company, Company.id == Posting.company_id)
    filtered = _apply_filters(base, filters, today, session=session)

    total = session.scalar(
        _apply_filters(
            select(func.count(Posting.id)).join(Company, Company.id == Posting.company_id),
            filters,
            today,
            session=session,
        )
    )

    rows = session.scalars(
        filtered.options(selectinload(Posting.company), selectinload(Posting.sources))
        # Newest first, with undated rows last rather than sorted arbitrarily.
        .order_by(Posting.posted_at.desc().nullslast(), Posting.first_seen_at.desc())
        .limit(filters.limit)
        .offset(filters.offset)
    ).all()

    return [_to_summary(p, today) for p in rows], int(total or 0)


def _to_summary(posting: Posting, today: date) -> PostingSummary:
    source_ids = sorted({s.source_id for s in posting.sources})
    return PostingSummary(
        id=posting.id,
        company_name=posting.company.name,
        title=posting.title,
        url=posting.url,
        season=posting.season,
        term_year=posting.term_year,
        term_label=_term_label(posting),
        term_rule=posting.term_rule,
        term_evidence=posting.term_evidence,
        employment_type=posting.employment_type,
        role_family=posting.role_family,
        sponsorship=posting.sponsorship,
        location_labels=posting.location_labels or [],
        is_remote=posting.is_remote,
        is_active=posting.is_active,
        description_available=posting.description_available,
        posted_at=posting.posted_at,
        age_days=_age_days(posting, today),
        source_ids=source_ids,
        source_count=len(source_ids),
    )


def _brief_out(description: str | None) -> PostingBriefOut | None:
    """Structure the description, or ``None`` when there is nothing to read."""
    from . import brief as brief_service

    if not description:
        return None
    report = brief_service.build(description)
    return PostingBriefOut(
        logistics=[
            BriefFactOut(kind=f.kind, label=f.label, value=f.value, evidence=f.evidence)
            for f in report.logistics
        ],
        process=[
            BriefFactOut(kind=f.kind, label=f.label, value=f.value, evidence=f.evidence)
            for f in report.process
        ],
        responsibilities=report.responsibilities,
        is_thin=report.is_thin,
    )


def _eligibility_out(session: Session, posting: Posting) -> EligibilityOut:
    """Check the posting's graduation window against the operator's profile.

    The single most valuable check for a student: applying outside a stated
    class-year window is the commonest wasted application there is.
    """
    from ..core.onboarding import load_profile
    from . import eligibility as eligibility_service

    profile = load_profile(session)
    check = eligibility_service.check_graduation(
        posting.description,
        graduation_year=profile.graduation_year if profile else None,
        employment_type=posting.employment_type,
    )
    return EligibilityOut(
        verdict=check.verdict.value,
        headline=check.headline,
        detail=check.detail,
        evidence=check.evidence,
        is_blocking=check.is_blocking,
    )


def get_posting(session: Session, posting_id, today: date | None = None) -> PostingDetail | None:
    today = today or datetime.now(UTC).date()
    posting = session.scalar(
        select(Posting)
        .where(Posting.id == posting_id)
        .options(selectinload(Posting.company), selectinload(Posting.sources))
    )
    if posting is None:
        return None

    summary = _to_summary(posting, today)
    assessment = assess(posting, source_count=summary.source_count, today=today)
    # Imported here rather than at module load to avoid a cycle: ranking imports
    # the schemas this module also builds.
    from .ranking import match_for_posting

    return PostingDetail(
        **summary.model_dump(),
        brief=_brief_out(posting.description),
        eligibility=_eligibility_out(session, posting),
        match=match_for_posting(session, posting),
        ghost=GhostAssessmentOut(
            label=assessment.label.value,
            summary=assessment.summary,
            signals=[
                GhostSignalOut(name=s.name, verdict=s.verdict.value, detail=s.detail)
                for s in assessment.signals
            ],
        ),
        description=posting.description,
        ats_vendor=posting.company.ats_vendor,
        ats_job_id=posting.ats_job_id,
        sources=[SourceSighting.model_validate(s) for s in posting.sources],
        first_seen_at=posting.first_seen_at,
        last_seen_at=posting.last_seen_at,
    )


def cycle_counts(session: Session, today: date | None = None) -> list[CycleCount]:
    """Active posting counts per applyable cycle.

    This is the number that answers "is there anything worth applying to right
    now?" for each of Fall 2026, Summer 2027 and the rest.
    """
    today = today or datetime.now(UTC).date()
    cycles = applyable_cycles(today)
    if not cycles:
        return []

    rows = session.execute(
        select(Posting.season, Posting.term_year, func.count(Posting.id))
        .where(Posting.is_active.is_(True), Posting.season.isnot(None))
        .where(_cycle_predicate(cycles))
        .group_by(Posting.season, Posting.term_year)
    ).all()

    by_cycle = {(season, year): count for season, year, count in rows}
    return [
        CycleCount(
            term_label=c.label,
            season=c.season,
            term_year=c.year,
            count=by_cycle.get((c.season, c.year), 0),
        )
        for c in cycles
        if by_cycle.get((c.season, c.year), 0) > 0
    ]


def source_health(session: Session) -> list[SourceHealth]:
    return list(session.scalars(select(SourceHealth).order_by(SourceHealth.source_id)))


def source_breakdown(session: Session) -> dict[str, int]:
    """How many live postings each source currently contributes."""
    rows = session.execute(
        select(PostingSource.source_id, func.count(func.distinct(PostingSource.posting_id)))
        .join(Posting, Posting.id == PostingSource.posting_id)
        .where(Posting.is_active.is_(True))
        .group_by(PostingSource.source_id)
        .order_by(func.count(func.distinct(PostingSource.posting_id)).desc())
    ).all()
    return {source_id: count for source_id, count in rows}
