"""
bonus.py -- a single bonus awarded for a fight (e.g. "Fight of the
Night"). Mirrors the `fighter_bonus` table in schema.sql exactly.
"""

from __future__ import annotations

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel


class FighterBonus(ScrapedModel):
    fight_id: str
    bonus_type: str

    @field_validator("bonus_type", mode="before")
    @classmethod
    def _strip_bonus_type(cls, v):
        return v.strip() if isinstance(v, str) else v