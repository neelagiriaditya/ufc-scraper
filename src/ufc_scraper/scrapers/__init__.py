"""
Public entry point for the `scrapers` package.

Anywhere else in the app (mainly main.py) should only ever write:

    from ufc_scraper.scrapers import EventsScraper, FightersScraper

    async with Database.connect() as db:
        await db.create_tables()
        await EventsScraper(db).run()
        await FightersScraper(db).run()

There is no FightsScraper -- ufcstats.com's fighter pages are the more
complete source of fight history (see fighters_scraper.py's docstring),
so FightersScraper alone covers fight discovery; EventsScraper only
runs to capture event location, which no fighter page shows.

BaseScraper is also exported for anyone who wants to add a new scraper
later -- inherit it, implement get_initial_jobs() and process_job(),
and it gets the same browser pool, retry logic, and error logging as
the built-in ones for free.
"""

from ufc_scraper.scrapers.base_scraper import BaseScraper
from ufc_scraper.scrapers.events_scraper import EventsScraper
from ufc_scraper.scrapers.fighters_scraper import FightersScraper

__all__ = ["BaseScraper", "EventsScraper", "FightersScraper"]