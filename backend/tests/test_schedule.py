"""The deadline calendar.

The one table whose failure mode is a missed interview, so these are mostly
about the two decisions that keep it honest.

Times are stored UTC and the employer's stated zone is kept beside them,
because "2pm Thursday" is not a time until you know whose 2pm. And "missed" is
derived from the clock rather than stored, so it becomes true at the moment the
window closes instead of when some job next runs.

DB tests run in a transaction rolled back afterwards, scoped to a fresh
user_id."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from lighthouse.core.db import engine
from lighthouse.core.models import (
    Company,
    OperatorProfile,
    Posting,
    ScheduledItem,
    ScheduleStatus,
)
from lighthouse.track import applications as track
from lighthouse.track import schedule

NOW = datetime(2026, 9, 9, 15, 0, tzinfo=UTC)
CHICAGO = ZoneInfo("America/Chicago")
NEW_YORK = "America/New_York"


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


def application(session, user_id):
    slug = uuid4().hex[:12]
    company = Company(name=f"Fixture {slug}", canonical_name=f"fixture {slug}")
    session.add(company)
    session.flush()
    posting = Posting(
        company_id=company.id,
        title="Software Engineer Intern",
        normalized_title="software engineer intern",
        url=f"https://ex.test/{slug}",
        canonical_url=f"https://ex.test/{slug}",
    )
    session.add(posting)
    session.flush()
    app, _ = track.get_or_create(session, posting.id, mark_saved=False, user_id=user_id)
    return app


def scheduled(session, user_id, *, closes, opens=None, stated=NEW_YORK, status=None, stage="OA"):
    item = ScheduledItem(
        user_id=user_id,
        application_id=application(session, user_id).id,
        stage_name=stage,
        window_opens=opens,
        window_closes=closes,
        stated_timezone=stated,
        status=status or ScheduleStatus.PENDING,
    )
    session.add(item)
    session.flush()
    return item


class TestBothZonesAreShown:
    def test_the_stated_zone_travels_with_the_time(self, session, user_id):
        """If the employer said Eastern, the operator needs to see Eastern next
        to their own clock — that is the string they will check the email
        against."""
        # 14:00 in New York on a September day is 13:00 in Chicago.
        item = scheduled(session, user_id, closes=datetime(2026, 9, 17, 18, 0, tzinfo=UTC))

        view = schedule.to_view(item, local=CHICAGO, now=NOW)

        assert view.closes.local.hour == 13
        assert view.closes.stated.hour == 14
        assert view.closes.stated_zone == NEW_YORK
        assert view.closes.differs is True
        assert "stated as 14:00 America/New_York" in view.closes.statement()

    def test_one_zone_is_not_repeated_back(self, session, user_id):
        """When both zones agree there is nothing to convert, and saying it
        twice is noise."""
        item = scheduled(
            session, user_id, closes=datetime(2026, 9, 17, 18, 0, tzinfo=UTC),
            stated="America/Chicago",
        )

        statement = schedule.to_view(item, local=CHICAGO, now=NOW).closes.statement()

        assert "stated as" not in statement

    def test_no_stated_zone_is_reported_as_unknown(self, session, user_id):
        """Null is not "the operator's zone". Assuming that is how an
        interview gets missed by an hour."""
        item = scheduled(
            session, user_id, closes=datetime(2026, 9, 17, 18, 0, tzinfo=UTC), stated=None
        )

        view = schedule.to_view(item, local=CHICAGO, now=NOW)

        assert view.closes.stated is None
        assert "no zone was stated" in view.closes.statement()

    def test_utc_is_preserved_exactly(self, session, user_id):
        closes = datetime(2026, 9, 17, 18, 0, tzinfo=UTC)
        item = scheduled(session, user_id, closes=closes)

        assert schedule.to_view(item, local=CHICAGO, now=NOW).closes.utc == closes

    def test_an_unknown_zone_falls_back_rather_than_raising(self):
        """A typo in a zone name must not be able to take down the calendar
        holding an interview time."""
        assert str(schedule.resolve_zone("Mars/Olympus_Mons")) == "UTC"
        assert str(schedule.resolve_zone(None)) == "UTC"
        assert str(schedule.resolve_zone("America/New_York")) == NEW_YORK


class TestMissedIsDerived:
    def test_a_closed_window_is_missed_without_anything_writing_it(self, session, user_id):
        item = scheduled(session, user_id, closes=NOW - timedelta(hours=3))

        view = schedule.to_view(item, local=CHICAGO, now=NOW)

        assert item.status is ScheduleStatus.PENDING, "nothing was written"
        assert view.is_missed is True
        assert view.urgency() == "missed"

    def test_completed_is_never_missed(self, session, user_id):
        item = scheduled(
            session, user_id, closes=NOW - timedelta(days=5), status=ScheduleStatus.COMPLETED
        )

        view = schedule.to_view(item, local=CHICAGO, now=NOW)

        assert view.is_missed is False
        assert view.urgency() == "done"

    def test_it_flips_at_the_deadline_not_when_a_job_runs(self, session, user_id):
        item = scheduled(session, user_id, closes=NOW + timedelta(minutes=30))

        before = schedule.to_view(item, local=CHICAGO, now=NOW)
        after = schedule.to_view(item, local=CHICAGO, now=NOW + timedelta(hours=1))

        assert before.is_missed is False
        assert after.is_missed is True


class TestReminderBands:
    @pytest.mark.parametrize(
        ("hours_out", "expected"),
        [
            (200, "upcoming"),
            (71, "soon"),
            (23, "today"),
            (1.5, "now"),
        ],
    )
    def test_urgency_escalates(self, session, user_id, hours_out, expected):
        item = scheduled(session, user_id, closes=NOW + timedelta(hours=hours_out))

        assert schedule.to_view(item, local=CHICAGO, now=NOW).urgency() == expected

    def test_a_completed_item_never_nags(self, session, user_id):
        item = scheduled(
            session, user_id, closes=NOW + timedelta(hours=1), status=ScheduleStatus.COMPLETED
        )

        assert schedule.to_view(item, local=CHICAGO, now=NOW).reminder_band is None


class TestUpcoming:
    def test_soonest_deadline_first(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(days=9), stage="Final")
        scheduled(session, user_id, closes=NOW + timedelta(days=2), stage="OA")

        rows = schedule.upcoming(session, user_id=user_id, now=NOW)

        assert [r.stage_name for r in rows] == ["OA", "Final"]

    def test_missed_items_are_kept(self, session, user_id):
        """Hiding a missed interview once it is too late to attend is hiding it
        exactly when it matters most."""
        scheduled(session, user_id, closes=NOW - timedelta(days=1), stage="Missed OA")

        rows = schedule.upcoming(session, user_id=user_id, now=NOW)

        assert [r.stage_name for r in rows] == ["Missed OA"]
        assert rows[0].is_missed is True

    def test_completed_items_are_hidden_by_default(self, session, user_id):
        scheduled(
            session, user_id, closes=NOW + timedelta(days=1), status=ScheduleStatus.COMPLETED
        )

        assert schedule.upcoming(session, user_id=user_id, now=NOW) == []
        assert len(schedule.upcoming(session, user_id=user_id, now=NOW, include_done=True)) == 1

    def test_the_horizon_trims_the_far_future(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(days=2), stage="Near")
        scheduled(session, user_id, closes=NOW + timedelta(days=60), stage="Far")

        rows = schedule.upcoming(session, user_id=user_id, now=NOW, horizon_days=7)

        assert [r.stage_name for r in rows] == ["Near"]

    def test_needs_attention_puts_missed_first(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(hours=1), stage="Imminent")
        scheduled(session, user_id, closes=NOW - timedelta(days=2), stage="Missed")
        scheduled(session, user_id, closes=NOW + timedelta(days=40), stage="Distant")

        rows = schedule.needs_attention(session, user_id=user_id, now=NOW)

        assert [r.stage_name for r in rows] == ["Missed", "Imminent"]


class TestOperatorZone:
    def test_the_profile_zone_is_used(self, session, user_id):
        session.add(OperatorProfile(user_id=user_id, timezone="Asia/Tokyo"))
        session.flush()

        assert str(schedule.operator_zone(session, user_id=user_id)) == "Asia/Tokyo"

    def test_no_profile_falls_back_to_utc(self, session, user_id):
        assert str(schedule.operator_zone(session, user_id=user_id)) == "UTC"

    def test_today_is_the_operators_today(self):
        """Server-local "today" is off by one for a good part of every day."""
        just_before_midnight_utc = datetime(2026, 9, 10, 2, 0, tzinfo=UTC)

        assert schedule.local_today(CHICAGO, now=just_before_midnight_utc).day == 9
        assert schedule.local_today(ZoneInfo("UTC"), now=just_before_midnight_utc).day == 10


class TestIcsExport:
    def test_it_is_a_valid_calendar_with_one_event_each(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(days=3), stage="OA")
        scheduled(session, user_id, closes=NOW + timedelta(days=9), stage="Final")

        ics = schedule.to_ics(schedule.upcoming(session, user_id=user_id, now=NOW), now=NOW)

        assert ics.startswith("BEGIN:VCALENDAR\r\n")
        assert ics.rstrip().endswith("END:VCALENDAR")
        assert ics.count("BEGIN:VEVENT") == 2
        assert ics.count("END:VEVENT") == 2

    def test_times_go_out_as_utc_instants(self, session, user_id):
        """The reader's calendar renders them in the reader's zone, which is
        correct. The employer's zone is a fact about the appointment and rides
        in the description instead."""
        scheduled(session, user_id, closes=datetime(2026, 9, 17, 18, 0, tzinfo=UTC))

        ics = schedule.to_ics(schedule.upcoming(session, user_id=user_id, now=NOW), now=NOW)

        assert "DTEND:20260917T180000Z" in ics
        assert "Employer stated 14:00 America/New_York" in ics

    def test_an_unstated_zone_is_said_out_loud(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(days=2), stated=None)

        ics = schedule.to_ics(schedule.upcoming(session, user_id=user_id, now=NOW), now=NOW)

        assert "No timezone was stated by the employer" in ics

    def test_special_characters_are_escaped(self, session, user_id):
        """An unescaped comma or semicolon splits an ICS field and quietly
        mangles the event in whatever calendar imports it."""
        scheduled(session, user_id, closes=NOW + timedelta(days=2), stage="OA; part 1, timed")

        ics = schedule.to_ics(schedule.upcoming(session, user_id=user_id, now=NOW), now=NOW)

        assert r"SUMMARY:OA\; part 1\, timed" in ics

    def test_a_duration_gives_the_event_a_start(self, session, user_id):
        scheduled(session, user_id, closes=NOW + timedelta(days=2))
        item = session.query(ScheduledItem).filter_by(user_id=user_id).one()
        item.duration_min = 60
        session.flush()

        ics = schedule.to_ics(schedule.upcoming(session, user_id=user_id, now=NOW), now=NOW)
        start = [ln for ln in ics.splitlines() if ln.startswith("DTSTART:")][0]
        end = [ln for ln in ics.splitlines() if ln.startswith("DTEND:")][0]

        assert start != end.replace("DTEND", "DTSTART")

    def test_an_empty_calendar_is_still_valid(self):
        ics = schedule.to_ics([], now=NOW)

        assert "BEGIN:VCALENDAR" in ics
        assert "BEGIN:VEVENT" not in ics


class TestWrites:
    def test_a_window_cannot_close_before_it_opens(self, session, user_id):
        app = application(session, user_id)

        with pytest.raises(ValueError, match="cannot close before"):
            schedule.create(
                session,
                application_id=app.id,
                stage_name="OA",
                window_opens=NOW + timedelta(days=5),
                window_closes=NOW + timedelta(days=1),
                user_id=user_id,
            )

    def test_a_naive_datetime_is_read_as_utc_not_server_local(self, session, user_id):
        """Arriving through the front door is still the same bug."""
        app = application(session, user_id)

        item = schedule.create(
            session,
            application_id=app.id,
            stage_name="OA",
            window_closes=datetime(2026, 9, 17, 18, 0),
            user_id=user_id,
        )

        assert item.window_closes == datetime(2026, 9, 17, 18, 0, tzinfo=UTC)

    def test_a_blank_stage_name_is_refused(self, session, user_id):
        app = application(session, user_id)

        with pytest.raises(ValueError, match="stage name"):
            schedule.create(
                session,
                application_id=app.id,
                stage_name="   ",
                window_closes=NOW,
                user_id=user_id,
            )
