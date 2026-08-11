"""
fights_scraper.py -- scrapes every fight for every event already saved
in the `event` table.

Two job types:
    "event" -- load an event-details page, find every fight URL on it,
               skip any already saved, queue a "fight" job for the rest.
    "fight" -- handled by BaseScraper.scrape_and_save_fight(), shared
               with fighters_scraper.py.

No in-memory dedup lock is needed here (unlike fighters_scraper.py):
each fight belongs to exactly one event, so it's only ever discovered
from one place, and the database check in _handle_event_job is enough
on its own.
"""

from __future__ import annotations

from ufc_scraper.parsers import parse_fight_urls_from_event, id_from_url
from ufc_scraper.scrapers.base_scraper import BaseScraper, Job


class FightsScraper(BaseScraper):
    name = "fights"

    async def get_initial_jobs(self) -> list[Job]:
        events = await self.db.events.get_all_sorted()
        print(f"Found {len(events)} event(s)")
        return [
            {
                "type": "event",
                "event_id": event["event_id"],
                "event_name": event["event_name"],
                "url": self.settings.urls.event_details.format(event_id=event["event_id"]),
                "entity_type": "event",
                "entity_id": event["event_id"],
            }
            for event in events
        ]

    async def process_job(self, tab, job: Job) -> None:
        if job["type"] == "event":
            await self._handle_event_job(tab, job)
        else:  # "fight"
            await self.scrape_and_save_fight(tab, job)

    async def _handle_event_job(self, tab, job: Job) -> None:
        html = await self.get_html(
            tab, job["url"], wait_selector="tr.js-fight-details-click[data-link]"
        )
        fight_urls = parse_fight_urls_from_event(html)

        queued = 0
        for fight_url in fight_urls:
            fight_id = id_from_url(fight_url)
            if await self.db.fights.fight_exists(fight_id):
                continue  # already scraped on a previous run -- skip

            queued += 1
            self._queue.put_nowait({
                "type": "fight",
                "event_id": job["event_id"],
                "fight_url": fight_url,
                "fight_id": fight_id,
                "entity_type": "fight",
                "entity_id": fight_id,
                "url": fight_url,
            })

        print(f"  [{self.name}] {job['event_name']}: {len(fight_urls)} fight(s), {queued} new")