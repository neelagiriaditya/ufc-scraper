"""
ufc_scraper -- scrapes fighter, event, and fight data from ufcstats.com
into a local SQLite database.

This file is intentionally small. It does NOT re-export everything from
every subpackage (database, models, parsers, scrapers) -- that would
mean `import ufc_scraper` always pulls in aiosqlite, pydantic, bs4, AND
nodriver, every single time, even for something as simple as checking
`__version__`. Instead, import what you need from where it actually
lives:

    from ufc_scraper.database import Database
    from ufc_scraper.scrapers import EventsScraper, FightersScraper
    from ufc_scraper.settings import get_settings

See main.py for the single entry point that runs the whole pipeline --
that's what `pixi run scrape` calls.
"""

__version__ = "0.1.0"