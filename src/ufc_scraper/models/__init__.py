"""
Public entry point for the `models` package.

Anywhere else in the app that needs a model should only ever write:

    from ufc_scraper.models import Fighter, Event, Fight, Round, FighterBonus, ScrapeError

...never reach into `models.fighter` / `models.event` / etc. directly.

ROUND_STAT_FIELDS is also exported here -- it's not a model, but the
list of round-table stat columns, reused by exporters/csv_exporter.py
so it sums exactly the same columns Round itself validates.
"""

from ufc_scraper.models.fighter import Fighter
from ufc_scraper.models.event import Event
from ufc_scraper.models.fight import Fight
from ufc_scraper.models.round import Round, ROUND_STAT_FIELDS
from ufc_scraper.models.bonus import FighterBonus
from ufc_scraper.models.scrape_error import ScrapeError

__all__ = [
    "Fighter", "Event", "Fight", "Round", "FighterBonus", "ScrapeError", "ROUND_STAT_FIELDS",
]