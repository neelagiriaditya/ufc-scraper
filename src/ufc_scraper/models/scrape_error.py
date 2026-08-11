"""
scrape_error.py -- one record of something that went wrong while
scraping. Mirrors the `scrape_error` table in schema.sql.

Note there's no `error_id` or `occurred_at` field here on purpose --
those are filled in automatically by the database (AUTOINCREMENT and
DEFAULT CURRENT_TIMESTAMP), so a caller never has to invent them.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel, blank_to_none

# What kind of page/entity the error happened on. Kept as a fixed set of
# choices (instead of a free-text string) so a typo like "fighht" can't
# quietly create a whole new, un-queryable category of error.
EntityType = Literal["event", "fighter", "fight"]


class ScrapeError(ScrapedModel):
    entity_type: EntityType
    entity_id: Optional[str] = None   # the event_id / fighter_id / fight_id, if known
    url: Optional[str] = None          # the page being loaded when this happened
    error_name: str                     # short label, e.g. "MissingRoundTables"
    description: Optional[str] = None   # full error message, for debugging
    resolved: bool = False

    @field_validator("entity_id", "url", "description", mode="before")
    @classmethod
    def _clean_blank(cls, v):
        return blank_to_none(v)