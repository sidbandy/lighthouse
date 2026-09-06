"""Wire shapes for company intelligence."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field


class WeekCountOut(BaseModel):
    week_starting: date
    count: int


class CycleOpeningOut(BaseModel):
    cycle_label: str
    total_postings: int
    company_count: int
    statement: str = Field(description="One sentence, every figure checkable against the rest.")
    trend: str = Field(description="Whether the cycle is still filling up. The 'am I late' answer.")
    busiest_week: WeekCountOut | None = None
    weeks: list[WeekCountOut] = Field(default_factory=list)
    earliest_posting_on: date | None = Field(
        default=None,
        description=(
            "The single earliest dated posting. Reported, but never used as the cycle's "
            "opening date -- one stale evergreen row is routinely years early."
        ),
    )


class TargetTimingOut(BaseModel):
    company_id: UUID
    company_name: str
    cycle_label: str
    has_opened: bool
    posting_count: int
    earliest_posting_on: date | None = None
    statement: str


class HistoricalOpeningOut(BaseModel):
    company_id: UUID
    company_name: str
    season: str
    cycles_observed: int
    is_measurable: bool = Field(
        description="False below two observed cycles. One date is not a pattern."
    )
    median_open: date | None = Field(
        default=None, description="Withheld below three observations: two dates have no middle."
    )
    note: str
