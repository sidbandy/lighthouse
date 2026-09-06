"""Cycle-open timing.

The half of differentiator #2 that was never built. Most of the work here was
finding out what the data can honestly support: the roadmap asked for a
per-company historical median open date, and the posting table -- six weeks old
on 6 Sep 2026 -- has 1,407 of 1,420 company-and-season pairs observed for
exactly one cycle. So `historical_opening` is written and refuses, and the
answerable question ("am I late for this cycle") is answered instead.

These tests are mostly about the refusals, and about the three ways of
inventing an opening date that were tried and rejected. The clock sits ahead of
every real row because conftest pins the suite to the live posting table
(roadmap M11.1)."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from lighthouse.companies import timing
from lighthouse.core.db import engine
from lighthouse.core.models import Company, OperatorTarget, Posting, Season

TODAY = date(2027, 3, 1)
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
# A cycle nothing real uses, so live rows cannot leak into the assertions.
TERM_YEAR = 2031


@pytest.fixture
def session():
    connection = engine.connect()
    transaction = connection.begin()
    sess = Session(bind=connection)
    try:
        yield sess
    finally:
        sess.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def user_id():
    return uuid4()


def company(session, name: str | None = None) -> Company:
    slug = uuid4().hex[:12]
    row = Company(name=name or f"Fixture {slug}", canonical_name=f"fixture {slug}")
    session.add(row)
    session.flush()
    return row


def posting(session, comp, *, posted_on: date | None, season=Season.SUMMER, year=TERM_YEAR):
    slug = uuid4().hex[:12]
    row = Posting(
        company_id=comp.id,
        title="Software Engineer Intern",
        normalized_title="software engineer intern",
        url=f"https://ex.test/{slug}",
        canonical_url=f"https://ex.test/{slug}",
        season=season,
        term_year=year,
        posted_at=datetime.combine(posted_on, datetime.min.time(), tzinfo=UTC)
        if posted_on
        else None,
        is_active=True,
    )
    session.add(row)
    session.flush()
    return row


class TestNoOpeningDateIsInvented:
    def test_one_stale_row_cannot_move_the_answer(self, session):
        """`min(posted_at)` was the first attempt. On real data a single 2023
        row made Summer 2027 look three years old."""
        comp = company(session)
        posting(session, comp, posted_on=date(2024, 1, 1))  # the stale one
        for i in range(30):
            posting(session, comp, posted_on=date(2027, 1, 4) + timedelta(days=i))

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert opening.first_posting_on == date(2024, 1, 1)
        assert "2024" not in opening.statement(TODAY)

    def test_the_statement_never_claims_a_start_date(self, session):
        comp = company(session)
        posting(session, comp, posted_on=date(2027, 1, 4))

        statement = timing.cycle_opening(
            session, season=Season.SUMMER, term_year=TERM_YEAR
        ).statement(TODAY)

        for word in ("opened", "opening", "opens"):
            assert word not in statement.lower()


class TestAmILate:
    def _weeks(self, session, comp, counts: list[int], *, ending: date):
        """`counts` are weekly totals, oldest first, ending in the week of `ending`."""
        for back, count in enumerate(reversed(counts)):
            week = ending - timedelta(weeks=back)
            for _ in range(count):
                posting(session, comp, posted_on=week)

    def test_a_filling_cycle_reads_as_rising(self, session):
        comp = company(session)
        self._weeks(session, comp, [2, 3, 20, 25], ending=TODAY - timedelta(days=1))

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert "still rising" in opening.trend(TODAY)

    def test_a_closing_cycle_reads_as_slowing(self, session):
        comp = company(session)
        self._weeks(session, comp, [25, 20, 3, 2], ending=TODAY - timedelta(days=1))

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert "slowing" in opening.trend(TODAY)

    def test_a_flat_cycle_reads_as_steady(self, session):
        comp = company(session)
        self._weeks(session, comp, [10, 10, 10, 10], ending=TODAY - timedelta(days=1))

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert "steady" in opening.trend(TODAY)

    def test_a_dead_cycle_says_so(self, session):
        comp = company(session)
        posting(session, comp, posted_on=TODAY - timedelta(days=200))

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert "no postings in the last month" in opening.trend(TODAY)


class TestTargets:
    def test_a_target_that_has_not_opened_is_the_point(self, session, user_id):
        """A company with no posting is invisible in a list of postings, which
        is exactly why it needs its own line."""
        silent = company(session, "Stripe")
        opened = company(session, "Optiver")
        posting(session, opened, posted_on=TODAY - timedelta(days=10))
        session.add_all(
            [
                OperatorTarget(user_id=user_id, company_id=silent.id),
                OperatorTarget(user_id=user_id, company_id=opened.id),
            ]
        )
        session.flush()

        rows = timing.target_timing(
            session, season=Season.SUMMER, term_year=TERM_YEAR, user_id=user_id, today=TODAY
        )

        assert [r.company_name for r in rows] == ["Stripe", "Optiver"], "silent first"
        assert rows[0].has_opened is False
        assert "No Summer 2031 posting seen yet" in rows[0].statement(TODAY)

    def test_the_earliest_row_is_called_earliest_not_opened(self, session, user_id):
        """A company's first dated row for a cycle is often an evergreen
        pipeline listing. Optiver's real one was an 'Expressions of Interest'
        posting ten months before its actual roles."""
        comp = company(session)
        posting(session, comp, posted_on=TODAY - timedelta(days=300))
        posting(session, comp, posted_on=TODAY - timedelta(days=5))
        session.add(OperatorTarget(user_id=user_id, company_id=comp.id))
        session.flush()

        (row,) = timing.target_timing(
            session, season=Season.SUMMER, term_year=TERM_YEAR, user_id=user_id, today=TODAY
        )

        assert "earliest" in row.statement(TODAY)
        assert "opened" not in row.statement(TODAY)


class TestHistoricalRefusal:
    def test_one_cycle_is_not_a_pattern(self, session):
        comp = company(session)
        posting(session, comp, posted_on=date(2027, 1, 4), year=TERM_YEAR)

        history = timing.historical_opening(
            session, company_id=comp.id, season=Season.SUMMER
        )

        assert history.cycles_observed == 1
        assert history.is_measurable is False
        assert history.median_open is None
        assert "One date is not a pattern" in history.note

    def test_two_cycles_are_reported_without_a_median(self, session):
        """Two dates have no middle. The observations are shown; the median is
        withheld rather than faked from an average."""
        comp = company(session)
        posting(session, comp, posted_on=date(2027, 1, 4), year=TERM_YEAR)
        posting(session, comp, posted_on=date(2028, 1, 10), year=TERM_YEAR + 1)

        history = timing.historical_opening(session, company_id=comp.id, season=Season.SUMMER)

        assert history.is_measurable is True
        assert history.median_open is None
        assert "A median needs a third" in history.note

    def test_three_cycles_earn_a_median(self, session):
        comp = company(session)
        for offset, day in enumerate([date(2027, 1, 4), date(2028, 1, 10), date(2029, 1, 7)]):
            posting(session, comp, posted_on=day, year=TERM_YEAR + offset)

        history = timing.historical_opening(session, company_id=comp.id, season=Season.SUMMER)

        assert history.cycles_observed == 3
        assert history.median_open == date(2028, 1, 10)
        assert "Typically opens around 10 Jan" in history.note

    def test_a_company_never_seen_says_so(self, session):
        comp = company(session)

        history = timing.historical_opening(session, company_id=comp.id, season=Season.SUMMER)

        assert history.cycles_observed == 0
        assert history.is_measurable is False
        assert "has not seen" in history.note


class TestDatesAreReadInUtc:
    def test_a_midnight_utc_posting_keeps_its_date(self, session):
        """`timestamptz::date` casts in the session timezone, so on a server
        set to America/Chicago a posting stamped midnight UTC came back as the
        previous day — every date here off by one, and differently depending on
        where it ran. Caught by a test expecting 10 Jan and getting 9 Jan."""
        session.execute(__import__("sqlalchemy").text("SET TIME ZONE 'America/Chicago'"))
        comp = company(session)
        midnight_utc = datetime(2028, 1, 10, 0, 0, tzinfo=UTC)
        row = posting(session, comp, posted_on=None)
        row.posted_at = midnight_utc
        session.flush()

        history = timing.historical_opening(session, company_id=comp.id, season=Season.SUMMER)

        assert history.observations == [(TERM_YEAR, date(2028, 1, 10))]

    def test_week_buckets_are_utc_too(self, session):
        """`date_trunc('week', ...)` has the same problem, and a week boundary
        landing in the wrong bucket moves the trend comparison."""
        session.execute(__import__("sqlalchemy").text("SET TIME ZONE 'America/Chicago'"))
        comp = company(session)
        row = posting(session, comp, posted_on=None)
        row.posted_at = datetime(2028, 1, 10, 0, 0, tzinfo=UTC)  # a Monday, UTC
        session.flush()

        opening = timing.cycle_opening(session, season=Season.SUMMER, term_year=TERM_YEAR)

        assert [w.week_starting for w in opening.weeks] == [date(2028, 1, 10)]
