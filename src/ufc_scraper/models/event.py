"""
event.py -- one UFC event (a fight night). Mirrors the `event` table in
schema.sql exactly.
"""

from __future__ import annotations

from datetime import date as _date
from typing import Optional

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel, blank_to_none, parse_date


class Event(ScrapedModel):
    event_id: str
    event_name: str
    date: Optional[_date] = None
    location: Optional[str] = None

    @field_validator("location", mode="before")
    @classmethod
    def _clean_location(cls, v):
        return blank_to_none(v)

    @field_validator("date", mode="before")
    @classmethod
    def _clean_date(cls, v):
        return parse_date(v)