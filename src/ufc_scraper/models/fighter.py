"""
fighter.py -- one fighter's bio and career stats, as scraped from their
fighter-details page. Mirrors the `fighter` table in schema.sql exactly:
every field name here is a column name there.
"""

from __future__ import annotations

from datetime import date as _date
from typing import Optional

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel, blank_to_none, extract_number, parse_date, percent_to_int


class Fighter(ScrapedModel):
    fighter_id: str
    fighter_name: str
    fighter_nick_name: Optional[str] = None
    height: Optional[str] = None          # kept raw, e.g. "5' 11\"" -- not a real unit to compute with
    weight_lbs: Optional[int] = None
    reach_inches: Optional[int] = None
    stance: Optional[str] = None
    dob: Optional[_date] = None
    slpm: Optional[float] = None          # significant strikes landed per minute
    str_acc: Optional[int] = None         # percent, e.g. "45%" -> 45
    sapm: Optional[float] = None          # significant strikes absorbed per minute
    str_def: Optional[int] = None         # percent
    td_avg: Optional[float] = None        # takedowns per 15 minutes
    td_acc: Optional[int] = None          # percent
    td_def: Optional[int] = None          # percent
    sub_avg: Optional[float] = None       # submission attempts per 15 minutes

    # -- simple "blank string becomes None" fields --------------------------

    @field_validator("fighter_nick_name", "height", "stance", mode="before")
    @classmethod
    def _clean_blank(cls, v):
        return blank_to_none(v)

    # -- whole-number fields that may arrive with extra text ("84 in") ------

    @field_validator("weight_lbs", "reach_inches", mode="before")
    @classmethod
    def _clean_whole_number(cls, v):
        v = extract_number(v)
        return round(float(v)) if v is not None else None

    # -- percentage fields ("45%" -> 45) -------------------------------------

    @field_validator("str_acc", "str_def", "td_acc", "td_def", mode="before")
    @classmethod
    def _clean_percent(cls, v):
        return percent_to_int(v)

    # -- decimal stat fields --------------------------------------------------

    @field_validator("slpm", "sapm", "td_avg", "sub_avg", mode="before")
    @classmethod
    def _clean_decimal(cls, v):
        return blank_to_none(v)

    # -- date of birth ----------------------------------------------------------

    @field_validator("dob", mode="before")
    @classmethod
    def _clean_dob(cls, v):
        return parse_date(v)