"""
event_parser.py -- turns the "all completed events" listing page into
Event models. That's the only page this file handles: fight discovery
now happens entirely through fighter pages (see fighter_parser.py /
fighters_scraper.py), so there's no event-details-page parsing here
anymore -- an event's location is all EventsScraper needs from this
page.
"""

from __future__ import annotations

from ufc_scraper.models import Event
from ufc_scraper.parsers.base import make_soup


def parse_events_list(html: str) -> list[Event]:
    """Parses http://ufcstats.com/statistics/events/completed?page=all
    into one Event per row.

    The page's first row is a table header repeating the same CSS
    classes as the data rows for date/location, so both lists have their
    first element skipped ([1:]) to line up with the event name/link
    list, which doesn't include a header entry.
    """
    soup = make_soup(html)

    links = soup.select("a.b-link.b-link_style_black")
    dates = soup.select("span.b-statistics__date")[1:]
    locations = soup.select(
        ".b-statistics__table-col.b-statistics__table-col_style_big-top-padding"
    )[1:]

    events = []
    for link, date, location in zip(links, dates, locations):
        events.append(
            Event(
                event_id=link["href"].rstrip("/").rsplit("/", 1)[-1],
                event_name=link.get_text(strip=True),
                date=date.get_text(strip=True),
                location=location.get_text(strip=True),
            )
        )
    return events