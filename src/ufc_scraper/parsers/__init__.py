"""
Public entry point for the `parsers` package.

Anywhere else in the app that needs to parse HTML should only ever
write:

    from ufc_scraper.parsers import (
        parse_events_list,
        parse_fighter_list_urls,
        parse_fighter_page,
        parse_fight_page,
    )

...never reach into `parsers.event_parser` / `parsers.fight_parser` /
`parsers.fighter_parser` directly.
"""

from ufc_scraper.parsers.event_parser import parse_events_list
from ufc_scraper.parsers.fighter_parser import parse_fighter_list_urls, parse_fighter_page
from ufc_scraper.parsers.fight_parser import parse_fight_page
from ufc_scraper.parsers.base import FightReference, FighterPageResult, FightPageResult, id_from_url

__all__ = [
    "parse_events_list",
    "parse_fighter_list_urls",
    "parse_fighter_page",
    "parse_fight_page",
    "FightReference",
    "FighterPageResult",
    "FightPageResult",
    "id_from_url",
]