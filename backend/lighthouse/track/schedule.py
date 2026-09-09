"""The deadline calendar.

Spec §4.4, and the one module whose failure mode is a missed interview. Two
decisions carry most of the weight.

**Times are stored in UTC and rendered into a zone on the way out, with the
employer's stated zone kept beside them.** "2pm Thursday" is not a time until
you know whose 2pm. Storing a local time would quietly rewrite the appointment
the first time the operator travelled, and dropping the stated zone would leave
the conversion to be assumed rather than shown -- which is the failure this
whole module exists to prevent.

**"Missed" is derived, never stored.** A window that closed without being
completed is missed at the moment it closes, and a stored flag would need a job
to write it and would read as correct while it was stale. Everything here is a
comparison against the clock, so it is true whenever it is asked.

Reminders escalate at 72h, 24h and 2h before the window closes. Those bands are
the operator's own local days, not the server's -- see :func:`local_today`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.models import Application, Posting, ScheduledItem, ScheduleStatus

# Hours before a window closes at which the reminder changes tone. Escalating
# rather than repeating: a message that says the same thing three times trains
# the operator to ignore the first two.
REMINDER_BANDS_HOURS = (72, 24, 2)

DEFAULT_TIMEZONE = "UTC"


def resolve_zone(name: str | None) -> ZoneInfo:
    """A zone from a name, falling back to UTC rather than raising.

    An unknown zone string must not be able to take down the calendar that is
    holding an interview time. It falls back and the caller can say so.
    """
    if not name:
        return ZoneInfo(DEFAULT_TIMEZONE)
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE)


def operator_zone(session: Session, *, user_id: uuid.UUID | None = None) -> ZoneInfo:
    """The zone the operator reads times in."""
    from ..core.onboarding import load_profile

    profile = load_profile(session, user_id=user_id)
    return resolve_zone(profile.timezone if profile else None)


def local_today(zone: ZoneInfo, *, now: datetime | None = None) -> date:
    """Today, in the operator's zone.

    `datetime.now(UTC).date()` is the server's today, which is off by one for
    a good part of every day depending on where the server is -- the same class
    of bug the KNOWN_GAPS entry on silence describes.
    """
    return (now or datetime.now(UTC)).astimezone(zone).date()


@dataclass(frozen=True, slots=True)
class RenderedTime:
    """One instant, said in both zones, with the conversion shown.

    Never just the operator's local time: if the employer said Eastern, the
    operator needs to see that Eastern time next to their own, because that is
    the string they will be checking against the email.
    """

    utc: datetime
    local: datetime
    local_zone: str
    stated: datetime | None
    stated_zone: str | None

    @property
    def differs(self) -> bool:
        """Whether the two zones disagree about the wall clock."""
        if self.stated is None:
            return False
        return self.stated.utcoffset() != self.local.utcoffset()

    def statement(self) -> str:
        base = f"{self.local:%a %d %b, %H:%M} {self.local_zone}"
        if self.stated is not None and self.differs:
            return f"{base} — stated as {self.stated:%H:%M} {self.stated_zone}"
        if self.stated_zone is None:
            return f"{base} (no zone was stated)"
        return base


@dataclass(frozen=True, slots=True)
class ScheduledView:
    """One scheduled item, resolved against a clock and a pair of zones."""

    item_id: uuid.UUID
    application_id: uuid.UUID
    stage_name: str
    note: str | None
    posting_title: str
    company_name: str
    status: ScheduleStatus
    duration_min: int | None
    closes: RenderedTime
    opens: RenderedTime | None
    hours_remaining: float

    @property
    def is_missed(self) -> bool:
        """Derived, never stored. True the moment the window closes unmet."""
        return self.hours_remaining < 0 and self.status is not ScheduleStatus.COMPLETED

    @property
    def is_done(self) -> bool:
        return self.status is ScheduleStatus.COMPLETED

    @property
    def reminder_band(self) -> int | None:
        """The tightest band this item has crossed, in hours, or None."""
        if self.is_done or self.hours_remaining < 0:
            return None
        return next((b for b in sorted(REMINDER_BANDS_HOURS) if self.hours_remaining <= b), None)

    def urgency(self) -> str:
        if self.is_done:
            return "done"
        if self.is_missed:
            return "missed"
        band = self.reminder_band
        if band is None:
            return "upcoming"
        return {2: "now", 24: "today", 72: "soon"}[band]

    def statement(self) -> str:
        """What to do about it, and by when. Every word checkable."""
        if self.is_done:
            return f"{self.stage_name} — completed."
        if self.is_missed:
            hours = abs(self.hours_remaining)
            when = f"{hours / 24:.0f} days ago" if hours >= 48 else f"{hours:.0f} hours ago"
            return (
                f"{self.stage_name} — the window closed {when} and it is not marked "
                "completed."
            )
        if self.hours_remaining <= 2:
            return f"{self.stage_name} — closes in under 2 hours. {self.closes.statement()}"
        if self.hours_remaining <= 24:
            return f"{self.stage_name} — closes today. {self.closes.statement()}"
        days = self.hours_remaining / 24
        return f"{self.stage_name} — {days:.0f} days left. {self.closes.statement()}"


def _render(
    moment: datetime | None, *, local: ZoneInfo, stated: str | None
) -> RenderedTime | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        # A naive datetime reaching here would be read as server-local by
        # astimezone, which is exactly the mistake this module is about.
        moment = moment.replace(tzinfo=UTC)
    stated_zone = resolve_zone(stated) if stated else None
    return RenderedTime(
        utc=moment.astimezone(UTC),
        local=moment.astimezone(local),
        local_zone=str(local),
        stated=moment.astimezone(stated_zone) if stated_zone else None,
        stated_zone=stated if stated else None,
    )


def to_view(
    item: ScheduledItem,
    *,
    local: ZoneInfo,
    now: datetime | None = None,
    posting: Posting | None = None,
) -> ScheduledView:
    now = now or datetime.now(UTC)
    closes = _render(item.window_closes, local=local, stated=item.stated_timezone)
    assert closes is not None  # window_closes is NOT NULL
    return ScheduledView(
        item_id=item.id,
        application_id=item.application_id,
        stage_name=item.stage_name,
        note=item.note,
        posting_title=posting.title if posting else "—",
        company_name=(posting.company.name if posting and posting.company else "—"),
        status=item.status,
        duration_min=item.duration_min,
        closes=closes,
        opens=_render(item.window_opens, local=local, stated=item.stated_timezone),
        hours_remaining=(closes.utc - now).total_seconds() / 3600,
    )


def upcoming(
    session: Session,
    *,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
    horizon_days: int | None = None,
    include_done: bool = False,
) -> list[ScheduledView]:
    """Everything on the calendar, soonest deadline first.

    Missed items are kept rather than filtered out. An interview whose window
    closed without being completed is the single most important thing this
    module can tell the operator, and hiding it once it is too late to attend
    would be hiding it exactly when it matters.
    """
    from ..core.config import get_settings

    uid = user_id or get_settings().operator_id
    now = now or datetime.now(UTC)
    zone = operator_zone(session, user_id=uid)

    stmt = (
        select(ScheduledItem, Posting)
        .join(Application, Application.id == ScheduledItem.application_id)
        .outerjoin(Posting, Posting.id == Application.posting_id)
        .where(ScheduledItem.user_id == uid)
        .order_by(ScheduledItem.window_closes)
    )
    if horizon_days is not None:
        stmt = stmt.where(ScheduledItem.window_closes <= now + timedelta(days=horizon_days))
    if not include_done:
        stmt = stmt.where(ScheduledItem.status != ScheduleStatus.COMPLETED)

    return [
        to_view(item, local=zone, now=now, posting=posting)
        for item, posting in session.execute(stmt).all()
    ]


def needs_attention(
    session: Session,
    *,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> list[ScheduledView]:
    """Missed items first, then whatever has crossed a reminder band."""
    rows = upcoming(session, user_id=user_id, now=now)
    flagged = [v for v in rows if v.is_missed or v.reminder_band is not None]
    flagged.sort(key=lambda v: (not v.is_missed, v.hours_remaining))
    return flagged


# --------------------------------------------------------------------------
# Writes
# --------------------------------------------------------------------------


def create(
    session: Session,
    *,
    application_id: uuid.UUID,
    stage_name: str,
    window_closes: datetime,
    window_opens: datetime | None = None,
    stated_timezone: str | None = None,
    duration_min: int | None = None,
    note: str | None = None,
    status: ScheduleStatus = ScheduleStatus.PENDING,
    user_id: uuid.UUID | None = None,
) -> ScheduledItem:
    """Add a dated commitment to an application.

    Manual entry is the only path until company processes exist, and that is
    fine: a hand-typed OA window is worth far more than none, and there may be
    one open this month.
    """
    from ..core.config import get_settings

    if not stage_name.strip():
        raise ValueError("a scheduled item needs a stage name")
    if window_opens is not None and window_opens > window_closes:
        raise ValueError("the window cannot close before it opens")

    item = ScheduledItem(
        user_id=user_id or get_settings().operator_id,
        application_id=application_id,
        stage_name=stage_name.strip(),
        note=(note or "").strip() or None,
        window_opens=_as_utc(window_opens),
        window_closes=_as_utc(window_closes),
        stated_timezone=stated_timezone or None,
        duration_min=duration_min,
        status=status,
    )
    session.add(item)
    session.flush()
    return item


def _as_utc(moment: datetime | None) -> datetime | None:
    """Normalise to UTC, treating a naive datetime as already UTC.

    A naive value here would otherwise be stored as though it were server-local
    -- the exact failure this module exists to prevent, arriving through the
    front door.
    """
    if moment is None:
        return None
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def set_status(
    session: Session,
    item_id: uuid.UUID,
    status: ScheduleStatus,
    *,
    user_id: uuid.UUID | None = None,
) -> ScheduledItem | None:
    from ..core.config import get_settings

    uid = user_id or get_settings().operator_id
    item = session.scalar(
        select(ScheduledItem).where(ScheduledItem.id == item_id, ScheduledItem.user_id == uid)
    )
    if item is None:
        return None
    item.status = status
    session.flush()
    return item


def delete(session: Session, item_id: uuid.UUID, *, user_id: uuid.UUID | None = None) -> bool:
    from ..core.config import get_settings

    uid = user_id or get_settings().operator_id
    item = session.scalar(
        select(ScheduledItem).where(ScheduledItem.id == item_id, ScheduledItem.user_id == uid)
    )
    if item is None:
        return False
    session.delete(item)
    return True


# --------------------------------------------------------------------------
# Calendar export
# --------------------------------------------------------------------------


def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def to_ics(views: list[ScheduledView], *, now: datetime | None = None) -> str:
    """An ICS feed of the calendar.

    Written by hand rather than pulling a dependency: the file is a dozen
    lines, every calendar app agrees on this subset, and everything here is
    already UTC so there are no VTIMEZONE blocks to get wrong.

    Times go out as UTC instants (the trailing Z). The operator's calendar then
    renders them in whatever zone that device is in, which is the correct
    behaviour and the reason the stated zone is repeated in the description
    rather than being used as the event's zone.
    """
    now = now or datetime.now(UTC)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Lighthouse//Deadline calendar//EN",
        "CALSCALE:GREGORIAN",
    ]
    for view in views:
        summary = f"{view.stage_name} — {view.company_name}"
        start = view.opens.utc if view.opens else view.closes.utc
        end = view.closes.utc
        if view.duration_min and view.opens is None:
            start = end - timedelta(minutes=view.duration_min)

        description = [view.posting_title]
        if view.closes.stated_zone:
            description.append(
                f"Employer stated {view.closes.stated:%H:%M} {view.closes.stated_zone}."
            )
        else:
            description.append("No timezone was stated by the employer.")
        if view.note:
            description.append(view.note)

        lines += [
            "BEGIN:VEVENT",
            f"UID:{view.item_id}@lighthouse",
            f"DTSTAMP:{_ics_stamp(now)}",
            f"DTSTART:{_ics_stamp(start)}",
            f"DTEND:{_ics_stamp(end)}",
            f"SUMMARY:{_ics_escape(summary)}",
            f"DESCRIPTION:{_ics_escape(' '.join(description))}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    # RFC 5545 wants CRLF.
    return "\r\n".join(lines) + "\r\n"
