"""
base.py -- shared foundation for every parser in this folder.

A "parser" in this app has one job: take raw HTML (a string) and return
clean model objects (Fighter, Event, Fight, ...). Parsers never touch a
browser and never touch the database -- that keeps them trivial to test
(just feed them a saved HTML string) and easy to reason about.

What lives here:
    - make_soup(): every parser builds its BeautifulSoup object the same
      way, using the fast `lxml` parser (not the slower built-in
      `html.parser`) -- written once so nobody accidentally uses the slow
      one in a new file later.
    - id_from_url(): ufcstats.com URLs all end in ".../thing-details/<id>"
      -- this pulls that <id> off, used for fighters, events, and fights
      alike.
    - FightReference / FighterPageResult / FightPageResult: small named
      tuples so parser return values are self-explanatory
      (`result.fighter`, not `result[0]`).
"""

from __future__ import annotations

from typing import NamedTuple

from bs4 import BeautifulSoup

from ufc_scraper.models import Event, Fight, FighterBonus, Round
from ufc_scraper.models import Fighter as FighterModel


def make_soup(html: str) -> BeautifulSoup:
    """Every parser in this app builds its soup the same way -- using
    `lxml`, which is significantly faster than Python's built-in
    `html.parser` on pages this size."""
    return BeautifulSoup(html, "lxml")


def id_from_url(url: str) -> str:
    """'http://ufcstats.com/fighter-details/23024fdfc966410a' -> '23024fdfc966410a'.
    Works the same way for fighter-details, event-details, and
    fight-details URLs -- they all end in '.../<id>'."""
    return url.rstrip("/").rsplit("/", 1)[-1]


class FightReference(NamedTuple):
    """One fight, as discovered from a fighter's history table -- just
    enough to queue up a "go scrape this fight" job. `fight_parser.py`
    turns this into full data once the fight's own page is loaded."""
    fight_id: str
    fight_url: str
    event_id: str


class FighterPageResult(NamedTuple):
    """Everything found on one fighter-details page."""
    fighter: FighterModel
    events: list[Event]
    fight_refs: list[FightReference]


class FightPageResult(NamedTuple):
    """Everything found on one fight-details page.

    `warnings` is usually empty. It's populated when part of the page
    couldn't be parsed (most commonly: no round-by-round tables at all,
    which is normal for older UFC events) -- the fighters/fight/bonuses
    that WERE parsed successfully are still returned and should still be
    saved. The caller (a scraper) is expected to log each warning via
    `db.errors.log(...)` so it can be revisited later, rather than
    silently losing that partial data or crashing the whole job.

    No default value is given for `warnings` deliberately: a mutable
    default like `= []` on a NamedTuple would be shared by every
    instance that didn't pass one explicitly, which can cause one
    fight's warning list to silently leak into another's. Always pass
    `warnings=[...]` explicitly (parse_fight_page always does)."""
    fighters: list[FighterModel]
    fight: Fight
    bonuses: list[FighterBonus]
    rounds: list[Round]
    warnings: list[str]  # no default on purpose -- see note below