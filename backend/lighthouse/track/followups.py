"""What to send after applying and after interviewing.

The networking cadence covers contacts: cold outreach, then a conversation's
thank-you and update. It never covered applications, which is where the most
consequential follow-up lives -- the thank-you after an interview, which is
expected within a day and noticed when it does not arrive.

One step per application, on a real date, with the fact that produced it. Nothing
is sent, and nothing is suggested without a reason the operator can check:

* **After an interview:** a thank-you, due the day of the interview. Once one is
  recorded, a check-in if the employer has said nothing for
  ``CHECK_IN_AFTER_INTERVIEW_DAYS``.
* **After applying:** a nudge, but only when the operator actually knows someone
  at the company. "Follow up on your application" with no one to write to is
  advice nobody can act on, so it is not given.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from .applications import ApplicationState, Stage

# When no timeline was stated at the interview. "You'll hear back within a week"
# is the usual line, and three days' grace past it is the usual advice; the
# reason text says this is a default, so it is never mistaken for their word.
CHECK_IN_AFTER_INTERVIEW_DAYS = 10
NUDGE_AFTER_APPLYING_BUSINESS_DAYS = 7


@dataclass(frozen=True, slots=True)
class FollowUp:
    application_id: uuid.UUID
    action: str
    due_on: date
    reason: str
    contact_name: str | None = None

    def days_until(self, today: date) -> int:
        return (self.due_on - today).days


def add_business_days(start: date, days: int) -> date:
    """``days`` weekdays after ``start``. Holidays are not modelled."""
    current = start
    remaining = days
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def _d(moment: datetime) -> date:
    return moment.astimezone(UTC).date()


def followup_for(
    state: ApplicationState,
    *,
    contact_at_company: str | None = None,
) -> FollowUp | None:
    """The one follow-up this application is owed, or None."""
    if not state.stage.is_live:
        return None

    interviews = [e for e in state.timeline if e.event_type == "interview_completed"]
    if interviews:
        last = max(interviews, key=lambda e: e.occurred_at)
        thanked = any(
            kind == "thank_you_sent" and at >= last.occurred_at for kind, at in state.actions
        )
        if not thanked:
            return FollowUp(
                application_id=state.application_id,
                action="Send a thank-you note",
                due_on=_d(last.occurred_at),
                reason=(
                    f"Interview on {_d(last.occurred_at).isoformat()}. It is expected "
                    "within a day, and noticed when it does not come."
                ),
                contact_name=contact_at_company,
            )
        heard_since = [
            e for e in state.timeline
            if e.occurred_at > last.occurred_at and e.event_type != "interview_completed"
        ]
        if heard_since:
            return None
        return FollowUp(
            application_id=state.application_id,
            action="Check in on the decision",
            due_on=_d(last.occurred_at) + timedelta(days=CHECK_IN_AFTER_INTERVIEW_DAYS),
            reason=(
                f"Nothing since the interview on {_d(last.occurred_at).isoformat()}. "
                f"{CHECK_IN_AFTER_INTERVIEW_DAYS} days is a default, not their timeline -- "
                "if they gave you one, wait for it plus a few days."
            ),
            contact_name=contact_at_company,
        )

    if state.stage is Stage.APPLIED and contact_at_company and state.applied_at:
        if state.last_employer_signal is not None:
            return None
        applied = _d(state.applied_at)
        return FollowUp(
            application_id=state.application_id,
            action=f"Nudge {contact_at_company}",
            due_on=add_business_days(applied, NUDGE_AFTER_APPLYING_BUSINESS_DAYS),
            reason=(
                f"Applied {applied.isoformat()}, no response, and you know someone there. "
                "A short note asking whether your application reached the team is fine."
            ),
            contact_name=contact_at_company,
        )
    return None
