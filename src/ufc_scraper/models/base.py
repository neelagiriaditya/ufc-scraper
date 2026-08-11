"""
base.py -- the shared foundation every model in this folder builds on.

Scraped websites never hand you clean data: numbers arrive as "45%",
missing values show up as "--" or "N/A" instead of being truly empty,
dates come in whatever format the site's designer liked. Rather than
repeat that cleanup logic in fighter.py AND round.py, it lives here once
and both files reuse it.

ScrapedModel is the parent every model (Fighter, Event, Fight, Round,
FighterBonus) inherits from. It gives them two things for free:
    - automatic whitespace trimming on every string field
    - `.to_row()`, which turns a model into a plain dict ready for the
      database layer -- so the database code never needs to know
      anything about pydantic.
"""

from __future__ import annotations

import re
from datetime import date as _date
from typing import Any, Optional

from dateutil import parser as _dateparser
from pydantic import BaseModel, ConfigDict

# Scraped tables render "no value" in several different ways -- all of
# these get treated as "this field is empty" (None) instead of failing
# validation.
_BLANK_TOKENS = {"", "-", "--", "n/a", "na", "none", "null"}

# Matches the first number (with an optional decimal point and minus
# sign) inside a messy string, e.g. "84.5 in" -> "84.5".
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


def blank_to_none(value: Any) -> Any:
    """Turns any of the "missing value" tokens scraped sites use into a
    real None, so pydantic's Optional[...] fields accept it cleanly."""
    if isinstance(value, str) and value.strip().lower() in _BLANK_TOKENS:
        return None
    return value


def percent_to_int(value: Any) -> Any:
    """'45%' -> '45' (still a string here -- pydantic converts it to int
    afterwards). Blank tokens still become None first."""
    value = blank_to_none(value)
    if isinstance(value, str):
        value = value.strip().rstrip("%")
    return value


def extract_number(value: Any) -> Optional[str]:
    """Pulls the first number out of a messy scraped string, e.g.
    'reach 84.5 in' -> '84.5'. Returns None if there's no number at all
    (which happens for blank/placeholder cells)."""
    value = blank_to_none(value)
    if isinstance(value, str):
        match = _NUMBER_RE.search(value)
        return match.group() if match else None
    return value


def parse_date(value: Any) -> Optional[_date]:
    """Leniently parses whatever date format the site uses (e.g.
    'Jan 20, 2024') into a real datetime.date. Blank tokens become None."""
    value = blank_to_none(value)
    if isinstance(value, str):
        return _dateparser.parse(value).date()
    return value


class ScrapedModel(BaseModel):
    """Parent class for every scraped data model.

    - str_strip_whitespace=True: every string field is auto-trimmed, so
      "  Jon Jones  " scraped from a page becomes "Jon Jones" with no
      extra work in each model.
    - to_row(): the one method the database layer depends on (see
      database/base_repository.py's `Row` protocol). Keeping it here
      means every model gets it automatically, with nothing to remember
      to add when a new model is created.
    """

    model_config = ConfigDict(str_strip_whitespace=True, populate_by_name=True)

    def to_row(self) -> dict[str, Any]:
        """Dict of column -> value, ready for a named-parameter INSERT."""
        return self.model_dump()