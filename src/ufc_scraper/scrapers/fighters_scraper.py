"""
fighters_scraper.py -- scrapes ufcstats.com's alphabetical fighter index
and, for every fighter found there, their full profile, every event
they've fought at, and every fight in their history.

Three job types:
    "letter"  -- load one letter's fighter-index page, queue a "fighter"
                 job for EVERY fighter found on it -- every run, with no
                 "already scraped" skip. See below for why.
    "fighter" -- load a fighter-details page: upserts their profile,
                 insert-or-ignores every event they've fought at, and
                 queues a "fight" job for each fight not already saved.
    "fight"   -- handled by BaseScraper.scrape_and_save_fight(), shared
                 with fights_scraper.py.

Why every fighter is re-scraped on every run, unconditionally: a
fighter's OWN page is the only place their fight history is discovered
(see the module docstring in main.py). A fighter who already had a
"complete" profile from a previous run can still have fought again
since then -- skipping them would mean skipping the one page that would
have revealed that new fight. So "already fully scraped" is no longer a
reason to skip a fighter; it's only ever a reason to skip a FIGHT
(fight rows are immutable once recorded -- a finished fight's stats
never change -- so `_known_fight_ids` below still prevents re-fetching
those). This does mean a full run revisits all ~thousands of fighter
pages every time rather than just new ones -- slower, but correct.
Events are unaffected: EventsScraper (main.py's other pipeline step)
already re-fetches the full completed-events listing every run and
insert-or-ignores it, so new events are picked up there regardless.

Why an in-memory dedup lock is still needed here (and isn't in
fights_scraper.py): the SAME fight can be discovered from both corners'
fighter pages, possibly concurrently, before either has committed
anything -- a database check alone can't prevent that race. The same
applies to a fighter being queued twice if two "letter" jobs happen to
list overlapping fighters (shouldn't normally happen, but costs nothing
to guard against). `self._lock` plus the in-memory sets below close
that gap on top of the database pre-check.
"""

from __future__ import annotations

import asyncio

from ufc_scraper.parsers import parse_fighter_list_urls, parse_fighter_page, id_from_url
from ufc_scraper.scrapers.base_scraper import BaseScraper, Job

_LETTERS = "abcdefghijklmnopqrstuvwxyz"


class FightersScraper(BaseScraper):
    name = "fighters"

    async def get_initial_jobs(self) -> list[Job]:
        # One-time setup. This runs once, before any worker starts, so
        # no lock is needed yet for these first reads.
        #
        # Fighters are NOT pre-loaded/skipped here anymore -- every
        # fighter found on the index gets a "fighter" job every run (see
        # module docstring). Only fights get a "known already" set,
        # since a finished fight's data can't change once saved.
        self._known_fight_ids: set[str] = await self.db.fights.get_all_ids()
        self._queued_fighter_ids: set[str] = set()
        self._lock = asyncio.Lock()

        print(
            f"Scraping ALL fighters this run (no skip) -- "
            f"{len(self._known_fight_ids)} fight(s) already saved and will be skipped"
        )

        return [
            {
                "type": "letter",
                "letter": letter,
                "url": self.settings.urls.fighters_list.format(letter=letter),
                "entity_type": "fighter",
                "entity_id": letter,
            }
            for letter in _LETTERS
        ]

    async def process_job(self, tab, job: Job) -> None:
        if job["type"] == "letter":
            await self._handle_letter_job(tab, job)
        elif job["type"] == "fighter":
            await self._handle_fighter_job(tab, job)
        else:  # "fight"
            await self.scrape_and_save_fight(tab, job)

    # -- job handlers ------------------------------------------------------

    async def _handle_letter_job(self, tab, job: Job) -> None:
        html = await self.get_html(tab, job["url"], wait_selector="table.b-statistics__table")
        fighter_urls = parse_fighter_list_urls(html)

        # Every fighter on this letter's page gets queued, every run --
        # no "already scraped" skip (see module docstring). The only
        # dedup left here is WITHIN this single run, so the same fighter
        # never gets queued/processed twice if the index happens to list
        # them more than once.
        queued = 0
        async with self._lock:
            for url in fighter_urls:
                fighter_id = id_from_url(url)
                if fighter_id in self._queued_fighter_ids:
                    continue
                self._queued_fighter_ids.add(fighter_id)
                self._queue.put_nowait({
                    "type": "fighter",
                    "fighter_id": fighter_id,
                    "fighter_url": url,
                    "entity_type": "fighter",
                    "entity_id": fighter_id,
                    "url": url,
                })
                queued += 1

        print(f"  [{self.name}] letter '{job['letter']}': {len(fighter_urls)} fighter(s), {queued} queued")

    async def _handle_fighter_job(self, tab, job: Job) -> None:
        html = await self.get_html(
            tab, job["fighter_url"], wait_selector="span.b-content__title-highlight"
        )
        result = parse_fighter_page(html, job["fighter_id"])

        async with self.db.transaction():
            # upsert=True: fills in a stub left by a fight page (see
            # ensure_stub), or overwrites a previous scrape with fresh data.
            await self.db.fighters.insert(result.fighter, upsert=True)
            for event in result.events:
                # upsert=False (default): never clobber a fuller event
                # row (e.g. one with a location) with this page's
                # location-less version -- fighter pages don't show it.
                await self.db.events.insert(event)

        self.progress["fighters_saved"] += 1

        new_fight_jobs = 0
        async with self._lock:
            for fight_ref in result.fight_refs:
                if fight_ref.fight_id in self._known_fight_ids:
                    continue
                self._known_fight_ids.add(fight_ref.fight_id)
                self._queue.put_nowait({
                    "type": "fight",
                    "fight_id": fight_ref.fight_id,
                    "fight_url": fight_ref.fight_url,
                    "event_id": fight_ref.event_id,
                    "entity_type": "fight",
                    "entity_id": fight_ref.fight_id,
                    "url": fight_ref.fight_url,
                })
                new_fight_jobs += 1

        print(
            f"  [{self.name}] {result.fighter.fighter_name} ({job['fighter_id']}): "
            f"{len(result.events)} event(s), {len(result.fight_refs)} fight(s), {new_fight_jobs} new"
        )