"""
events_scraper.py -- scrapes the single "all completed events" listing
page and saves every event on it.

This is the simplest scraper: there's exactly one page to load, so it
only ever needs one job and one browser tab (`max_concurrency = 1` below
stops the base class from opening extra tabs that would just sit idle).
"""

from __future__ import annotations

from ufc_scraper.parsers import parse_events_list
from ufc_scraper.scrapers.base_scraper import BaseScraper, Job


class EventsScraper(BaseScraper):
    name = "events"
    max_concurrency = 1  # only one page exists to load -- more tabs would be wasted

    async def get_initial_jobs(self) -> list[Job]:
        return [
            {
                "type": "events_list",
                "url": self.settings.urls.events_list,
                "entity_type": "event",
                "entity_id": None,
            }
        ]

    async def process_job(self, tab, job: Job) -> None:
        html = await self.get_html(
            tab, job["url"], wait_selector="a.b-link.b-link_style_black"
        )
        events = parse_events_list(html)

        await self.db.events.insert_many(events)
        self.progress["events_saved"] += len(events)
        print(f"  [{self.name}] saved {len(events)} event(s)")