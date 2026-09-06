"""Company intelligence endpoints."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.db import get_session
from ..core.models import Season
from . import timing
from .schemas import CycleOpeningOut, HistoricalOpeningOut, TargetTimingOut, WeekCountOut

router = APIRouter(prefix="/api/companies", tags=["companies"])


@router.get("/cycle-timing", response_model=CycleOpeningOut)
def cycle_timing(
    season: Season,
    term_year: int,
    session: Session = Depends(get_session),
    today: date | None = Query(default=None),
) -> CycleOpeningOut:
    """How a cycle is filling up across the market.

    Answers "am I late", which is answerable from one season. It does not
    answer "when does this cycle usually open", which is not -- see
    `companies.timing` for the measurement behind that refusal.
    """
    opening = timing.cycle_opening(session, season=season, term_year=term_year, today=today)
    peak = opening.peak_week
    return CycleOpeningOut(
        cycle_label=opening.cycle_label,
        total_postings=opening.total_postings,
        company_count=opening.company_count,
        statement=opening.statement(today),
        trend=opening.trend(today),
        busiest_week=WeekCountOut(week_starting=peak.week_starting, count=peak.count)
        if peak
        else None,
        weeks=[WeekCountOut(week_starting=w.week_starting, count=w.count) for w in opening.weeks],
        earliest_posting_on=opening.first_posting_on,
    )


@router.get("/target-timing", response_model=list[TargetTimingOut])
def target_timing(
    season: Season,
    term_year: int,
    session: Session = Depends(get_session),
    today: date | None = Query(default=None),
) -> list[TargetTimingOut]:
    """Each target company, and whether it has opened for this cycle.

    Targets with nothing yet sort first: a company that has not opened is
    invisible in a list of postings, which is the whole reason to ask.
    """
    return [
        TargetTimingOut(
            company_id=row.company_id,
            company_name=row.company_name,
            cycle_label=row.cycle_label,
            has_opened=row.has_opened,
            posting_count=row.posting_count,
            earliest_posting_on=row.first_posting_on,
            statement=row.statement(today),
        )
        for row in timing.target_timing(
            session, season=season, term_year=term_year, today=today
        )
    ]


@router.get("/{company_id}/opening-history", response_model=HistoricalOpeningOut)
def opening_history(
    company_id: UUID,
    season: Season,
    session: Session = Depends(get_session),
) -> HistoricalOpeningOut:
    """When this company has opened this season, across observed cycles.

    Almost always a refusal today, and that is the honest answer: Lighthouse
    has watched nearly every company for exactly one cycle, and one date is not
    a pattern. It starts answering after another cycle passes.
    """
    history = timing.historical_opening(session, company_id=company_id, season=season)
    if history.company_name == "—":
        raise HTTPException(status_code=404, detail="Company not found")
    return HistoricalOpeningOut(
        company_id=history.company_id,
        company_name=history.company_name,
        season=history.season.value,
        cycles_observed=history.cycles_observed,
        is_measurable=history.is_measurable,
        median_open=history.median_open,
        note=history.note,
    )
