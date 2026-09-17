"""Follow-ups owed on applications.

The networking cadence never covered applications, which is where the most
consequential follow-up lives: the thank-you after an interview. These pin when
each step is due, when nothing is owed, and the one rule that would quietly
break two other features if it slipped -- a thank-you is the operator acting,
not the employer responding, so it must not restart the silence clock."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from lighthouse.track import applications
from lighthouse.track.followups import (
    CHECK_IN_AFTER_INTERVIEW_DAYS,
    add_business_days,
    followup_for,
)


def at(y, m, d):
    return datetime(y, m, d, 15, 0, tzinfo=UTC)


def state(*events):
    app = SimpleNamespace(id=uuid4(), posting_id=uuid4(), notes=None, resume_version_id=None)
    entries = [SimpleNamespace(event_type=k, occurred_at=t, payload={}) for k, t in events]
    return applications.fold(app, entries)


class TestAfterAnInterview:
    def test_a_thank_you_is_due_the_same_day(self):
        s = state(("applied", at(2026, 9, 1)), ("interview_completed", at(2026, 9, 10)))

        step = followup_for(s)

        assert step.action == "Send a thank-you note"
        assert step.due_on == date(2026, 9, 10)
        assert "2026-09-10" in step.reason

    def test_once_thanked_the_next_step_is_a_check_in(self):
        s = state(
            ("applied", at(2026, 9, 1)),
            ("interview_completed", at(2026, 9, 10)),
            ("thank_you_sent", at(2026, 9, 10)),
        )

        step = followup_for(s)

        assert step.action == "Check in on the decision"
        assert (step.due_on - date(2026, 9, 10)).days == CHECK_IN_AFTER_INTERVIEW_DAYS
        assert "default, not their timeline" in step.reason

    def test_a_thank_you_for_an_earlier_round_does_not_count(self):
        s = state(
            ("interview_completed", at(2026, 9, 3)),
            ("thank_you_sent", at(2026, 9, 3)),
            ("interview_completed", at(2026, 9, 12)),
        )

        assert followup_for(s).action == "Send a thank-you note"

    def test_hearing_back_means_nothing_is_owed(self):
        s = state(
            ("interview_completed", at(2026, 9, 10)),
            ("thank_you_sent", at(2026, 9, 10)),
            ("final_round", at(2026, 9, 15)),
        )

        assert followup_for(s) is None

    def test_a_closed_application_owes_nothing(self):
        s = state(("interview_completed", at(2026, 9, 10)), ("rejected", at(2026, 9, 12)))

        assert followup_for(s) is None


class TestAfterApplying:
    def test_a_nudge_needs_someone_to_nudge(self):
        """Advice with nobody to send it to is not advice anyone can act on."""
        s = state(("applied", at(2026, 9, 1)))

        assert followup_for(s) is None
        assert followup_for(s, contact_at_company="Priya").action == "Nudge Priya"

    def test_it_counts_business_days(self):
        s = state(("applied", at(2026, 9, 4)))  # a Friday

        step = followup_for(s, contact_at_company="Priya")

        assert step.due_on == date(2026, 9, 15)

    def test_an_employer_response_ends_it(self):
        s = state(("applied", at(2026, 9, 1)), ("assessment_received", at(2026, 9, 3)))

        assert followup_for(s, contact_at_company="Priya") is None


class TestAThankYouIsNotAResponse:
    """If it counted as an employer signal, logging a thank-you would reset
    'N days since the last update' and move the application out of the light
    triage band -- both features silently wrong."""

    def test_it_does_not_restart_the_silence_clock(self):
        s = state(
            ("interview_completed", at(2026, 9, 1)),
            ("thank_you_sent", at(2026, 9, 20)),
        )

        assert s.last_employer_signal == at(2026, 9, 1)
        assert s.days_silent(date(2026, 9, 30)) == 29

    def test_it_is_not_a_stage(self):
        s = state(("applied", at(2026, 9, 1)), ("thank_you_sent", at(2026, 9, 2)))

        assert s.stage is applications.Stage.APPLIED
        assert all(e.event_type != "thank_you_sent" for e in s.timeline)
        assert s.actions == [("thank_you_sent", at(2026, 9, 2))]

    def test_the_api_accepts_it(self):
        assert "thank_you_sent" in applications.ACCEPTED_EVENTS

    def test_an_unknown_event_is_still_refused(self):
        with pytest.raises(ValueError, match="unknown event type"):
            applications.log_event(None, SimpleNamespace(id=uuid4()), "vibes")


def test_business_days_skip_weekends():
    assert add_business_days(date(2026, 9, 18), 1) == date(2026, 9, 21)  # Fri -> Mon
