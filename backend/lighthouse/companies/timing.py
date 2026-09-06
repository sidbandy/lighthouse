"""Cycle-open timing: is the season early or late, and who has not opened yet.

Differentiator #2 says applying in the first days beats applying well later.
Half of it shipped -- twice-daily ingest, and now alerts. The other half was
supposed to be "knows when a company's cycle has historically opened", and
that half is written here **and refuses to answer**, because the data to
answer it does not exist yet.

Measured on 6 Sep 2026: of 1,420 observed company-and-season pairs, 1,407 have
been seen for exactly one cycle and three have three or more. The posting table
starts on 24 July 2026. A "median open date" computed from a single observation
would be the posting's own date wearing a statistic's clothes, and the operator
would plan against it. So :func:`historical_opening` reports what it has seen
and says plainly when that is not enough -- the same refusal `funnel` makes
below n=10 and `attempts` makes below three. It starts answering after a second
cycle passes, which is time rather than code.

What *is* answerable from one season, and is the question actually being asked
in September, is where the market is now: when this cycle started appearing,
how fast it is ramping, and which of the operator's targets have not posted
yet. That needs no history at all -- it is this cycle, observed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from ..core.models import Company, OperatorTarget, Posting, Season

# There is no single date a cycle "opens", and this module tried three ways to
# invent one before accepting that.
#
# `min(posted_at)` is maximally sensitive to one stale row: 16 of Summer 2027's
# 1,564 postings predate 2026 and the earliest is dated 2023, three years
# before the cycle it claims. Optiver's earliest is an "Expressions of
# Interest" listing from October 2025 -- an evergreen pipeline row, not an
# opening. A fixed weekly threshold is arbitrary in a different way: at three a
# week the same data "opens" in December 2025 on a tail of seven stale rows.
# Scaling the threshold to the cycle's own peak is better and still wrong --
# Summer 2027 trickles from January 2026 (19 in one January week), stays flat
# for months, then ramps in late July, so the first week to cross any bar is a
# local spike whose date flips on noise.
#
# So no opening date is reported. What the operator is actually asking in
# September is "am I late", and that is answerable without inventing anything:
# how much volume there is, whether it is still rising, and how the last two
# weeks compare with the two before them. Those move with the data instead of
# with one row.
RISING_MARGIN = 1.15

# Two cycles is the least that can be called a pattern; below it there is one
# date, which is a fact about a posting rather than about a company.
MIN_CYCLES_FOR_PATTERN = 2
# A median wants a middle. Two observations have none, so it is withheld until
# there are three even though the observations themselves are reported at two.
MIN_CYCLES_FOR_MEDIAN = 3


@dataclass(frozen=True, slots=True)
class WeekCount:
    week_starting: date
    count: int


@dataclass(frozen=True, slots=True)
class CycleOpening:
    """How one cycle has opened across the whole market, this time round.

    Every figure is a count of rows Lighthouse has actually seen. Nothing is
    projected forward and no date is predicted.
    """

    cycle_label: str
    first_posting_on: date | None
    latest_posting_on: date | None
    total_postings: int
    company_count: int
    weeks: list[WeekCount] = field(default_factory=list)

    @property
    def peak_week(self) -> WeekCount | None:
        return max(self.weeks, key=lambda w: w.count) if self.weeks else None

    def _recent_totals(self, today: date) -> tuple[int, int]:
        """Postings in the last fortnight, and in the fortnight before it."""
        recent = sum(w.count for w in self.weeks if 0 <= (today - w.week_starting).days <= 14)
        prior = sum(w.count for w in self.weeks if 14 < (today - w.week_starting).days <= 28)
        return recent, prior

    def trend(self, today: date | None = None) -> str:
        """Whether the cycle is still filling up. The "am I late" question.

        A comparison of two fortnights rather than a claim about a date. It
        says nothing about what happens next -- only what has happened.
        """
        today = today or datetime.now(UTC).date()
        recent, prior = self._recent_totals(today)
        if recent == 0 and prior == 0:
            return "no postings in the last month"
        if prior == 0:
            return f"{recent} in the last fortnight, none in the fortnight before"
        if recent >= prior * RISING_MARGIN:
            return f"still rising — {recent} in the last fortnight against {prior} before it"
        if recent * RISING_MARGIN <= prior:
            return f"slowing — {recent} in the last fortnight against {prior} before it"
        return f"steady — {recent} in the last fortnight against {prior} before it"

    @property
    def is_measurable(self) -> bool:
        return self.total_postings > 0

    def statement(self, today: date | None = None) -> str:
        """One sentence, all of it checkable against the numbers above."""
        if not self.is_measurable:
            return f"No {self.cycle_label} postings have been seen yet."
        today = today or datetime.now(UTC).date()
        parts = [
            f"{self.total_postings} {self.cycle_label} postings from "
            f"{self.company_count} companies"
        ]
        if self.peak_week:
            parts.append(f"busiest week so far {self.peak_week.week_starting:%d %b %Y}")
        parts.append(self.trend(today))
        return ", ".join(parts) + "."


@dataclass(frozen=True, slots=True)
class TargetTiming:
    """One target company, and whether it has opened for a cycle yet."""

    company_id: uuid.UUID
    company_name: str
    cycle_label: str
    has_opened: bool
    first_posting_on: date | None
    posting_count: int

    def statement(self, today: date | None = None) -> str:
        if not self.has_opened:
            return f"No {self.cycle_label} posting seen yet."
        today = today or datetime.now(UTC).date()
        days = (today - self.first_posting_on).days if self.first_posting_on else None
        when = (
            "today"
            if days == 0
            else f"{days} days ago"
            if days is not None
            else "at an unknown date"
        )
        plural = "s" if self.posting_count != 1 else ""
        # "earliest", not "opened": a company's first dated row for a cycle is
        # often an evergreen pipeline listing rather than the cycle opening.
        return f"{self.posting_count} posting{plural}, earliest {when}."


@dataclass(frozen=True, slots=True)
class HistoricalOpening:
    """When a company has opened a season, across the cycles observed.

    The honest half of differentiator #2. It answers only when Lighthouse has
    watched the company through more than one cycle, which today is almost
    never -- see the module docstring.
    """

    company_id: uuid.UUID
    company_name: str
    season: Season
    observations: list[tuple[int, date]] = field(default_factory=list)

    @property
    def cycles_observed(self) -> int:
        return len(self.observations)

    @property
    def is_measurable(self) -> bool:
        return self.cycles_observed >= MIN_CYCLES_FOR_PATTERN

    @property
    def median_open(self) -> date | None:
        """Withheld below three observations: two dates have no middle."""
        if self.cycles_observed < MIN_CYCLES_FOR_MEDIAN:
            return None
        dates = sorted(d for _, d in self.observations)
        return dates[len(dates) // 2]

    @property
    def note(self) -> str:
        season = self.season.value.capitalize()
        if self.cycles_observed == 0:
            return (
                f"Lighthouse has not seen {self.company_name} post a {season} "
                "cycle at all."
            )
        if not self.is_measurable:
            year, when = self.observations[0]
            return (
                f"Only one {season} cycle observed ({season} {year}, first posting "
                f"{when:%d %b}). One date is not a pattern, so Lighthouse will not "
                "call it one — ask again after another cycle."
            )
        listed = ", ".join(f"{season} {y} on {d:%d %b}" for y, d in self.observations)
        if self.median_open is None:
            return f"Observed twice: {listed}. A median needs a third."
        return f"Typically opens around {self.median_open:%d %b}. Observed: {listed}."


def _utc_date(column):
    """A timestamptz as a UTC calendar date.

    `timestamptz::date` casts in the *session* timezone, so a posting stamped
    midnight UTC comes back as the previous day on a server set to, say,
    America/Chicago -- every date this module reports silently off by one, and
    differently depending on where it runs. Postings are stored in UTC, so the
    dates are read in UTC.
    """
    return cast(func.timezone("UTC", column), Date)


def _utc_week(column):
    """The Monday of the week a timestamp falls in, in UTC. Same reason."""
    return cast(func.date_trunc("week", func.timezone("UTC", column)), Date)


def _cycle_filter(stmt, season: Season, term_year: int):
    return stmt.where(Posting.season == season, Posting.term_year == term_year)


def cycle_opening(
    session: Session, *, season: Season, term_year: int, today: date | None = None
) -> CycleOpening:
    """How this cycle has opened across the market so far."""
    label = f"{season.value.capitalize()} {term_year}"

    totals = session.execute(
        _cycle_filter(
            select(
                func.count(Posting.id),
                func.count(func.distinct(Posting.company_id)),
                func.min(_utc_date(Posting.posted_at)),
                func.max(_utc_date(Posting.posted_at)),
            ),
            season,
            term_year,
        )
    ).one()
    total, companies, first_on, latest_on = totals

    week = _utc_week(Posting.posted_at)
    rows = session.execute(
        _cycle_filter(
            select(week, func.count(Posting.id)).where(Posting.posted_at.isnot(None)),
            season,
            term_year,
        )
        .group_by(week)
        .order_by(week)
    ).all()

    return CycleOpening(
        cycle_label=label,
        first_posting_on=first_on,
        latest_posting_on=latest_on,
        total_postings=int(total or 0),
        company_count=int(companies or 0),
        weeks=[WeekCount(week_starting=w, count=int(c)) for w, c in rows],
    )


def target_timing(
    session: Session,
    *,
    season: Season,
    term_year: int,
    user_id: uuid.UUID | None = None,
    today: date | None = None,
) -> list[TargetTiming]:
    """Each target company, and whether it has opened for this cycle.

    Targets with nothing yet sort first: they are the ones worth watching, and
    the whole point is that a company which has not opened is invisible in a
    list of postings.
    """
    from ..core.config import get_settings

    uid = user_id or get_settings().operator_id
    label = f"{season.value.capitalize()} {term_year}"

    rows = session.execute(
        select(
            Company.id,
            Company.name,
            func.count(Posting.id),
            func.min(_utc_date(Posting.posted_at)),
        )
        .join(OperatorTarget, OperatorTarget.company_id == Company.id)
        .outerjoin(
            Posting,
            (Posting.company_id == Company.id)
            & (Posting.season == season)
            & (Posting.term_year == term_year),
        )
        .where(OperatorTarget.user_id == uid)
        .group_by(Company.id, Company.name)
        .order_by(Company.name)
    ).all()

    out = [
        TargetTiming(
            company_id=cid,
            company_name=name,
            cycle_label=label,
            has_opened=int(count or 0) > 0,
            first_posting_on=first_on,
            posting_count=int(count or 0),
        )
        for cid, name, count, first_on in rows
    ]
    out.sort(key=lambda t: (t.has_opened, t.company_name))
    return out


def historical_opening(
    session: Session, *, company_id: uuid.UUID, season: Season
) -> HistoricalOpening:
    """When this company has opened this season, across observed cycles."""
    company = session.get(Company, company_id)
    rows = session.execute(
        select(Posting.term_year, func.min(_utc_date(Posting.posted_at)))
        .where(
            Posting.company_id == company_id,
            Posting.season == season,
            Posting.term_year.isnot(None),
            Posting.posted_at.isnot(None),
        )
        .group_by(Posting.term_year)
        .order_by(Posting.term_year)
    ).all()

    return HistoricalOpening(
        company_id=company_id,
        company_name=company.name if company else "—",
        season=season,
        observations=[(int(y), d) for y, d in rows if d is not None],
    )
