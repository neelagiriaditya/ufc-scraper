"""
fight.py -- one fight between two fighters, belonging to one event.
Mirrors the `fight` table in schema.sql exactly.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel, blank_to_none, extract_number

# What actually happened in the fight. Kept separate from winner_id
# because winner_id=None by itself is ambiguous -- it can't tell a draw
# apart from a no-contest apart from a status badge that simply failed
# to parse. "unknown" means exactly that last case: something on the
# page didn't match what was expected, which is worth noticing rather
# than silently treated the same as a draw.
ResultStatus = Literal["win", "draw", "no_contest", "unknown"]


class Fight(ScrapedModel):
    event_id: str
    fight_id: str
    weight_class: Optional[str] = None
    title_fight: bool = False
    r_id: str                              # red corner fighter_id
    b_id: str                              # blue corner fighter_id
    winner_id: Optional[str] = None
    result_status: ResultStatus = "unknown"
    method: Optional[str] = None
    round: Optional[int] = None
    time: Optional[str] = None             # raw mm:ss, e.g. "3:24" -- not a real time-of-day
    time_format: Optional[str] = None
    referee: Optional[str] = None
    details: Optional[str] = None

    @field_validator(
        "weight_class", "winner_id", "method", "time", "time_format", "referee", "details",
        mode="before",
    )
    @classmethod
    def _clean_blank(cls, v):
        return blank_to_none(v)

    @field_validator("result_status", mode="before")
    @classmethod
    def _clean_result_status(cls, v):
        v = blank_to_none(v)
        return v if v is not None else "unknown"

    @field_validator("title_fight", mode="before")
    @classmethod
    def _clean_title_fight(cls, v):
        if isinstance(v, str):
            return v.strip().lower() in {"1", "true", "yes", "y", "title"}
        return bool(v)

    @field_validator("round", mode="before")
    @classmethod
    def _clean_round(cls, v):
        v = extract_number(v)
        return round(float(v)) if v is not None else None