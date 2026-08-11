"""
error_repository.py -- every database operation about scraping errors,
and only errors, lives in this file.

This is what makes "just retry the failed ones" possible: every problem
hit during a run gets one row here, including the full job that failed
(as JSON, in `context`) -- not just its ID. That's what lets
get_unresolved_jobs() hand back something that can be pushed straight
back onto a scraper's queue and actually re-run, rather than just a
human-readable log entry you'd have to manually figure out how to retry.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from ufc_scraper.database.base_repository import BaseRepository


class ErrorRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="scrape_error", primary_keys=("error_id",))

    # -- writing -------------------------------------------------------------

    async def log(
        self,
        *,
        entity_type: str,
        error_name: str,
        entity_id: Optional[str] = None,
        url: Optional[str] = None,
        description: Optional[str] = None,
        context: Optional[dict[str, Any]] = None,
        commit: bool = True,
    ) -> None:
        """Records one scraping problem.

        `context`, if given, should be the exact job dict that failed
        (see scrapers/base_scraper.py's Job type) -- it's stored as JSON
        and is what get_unresolved_jobs() later hands back so the same
        job can be pushed straight back onto a scraper's queue and
        actually retried, not just logged for a human to read.

        Example:
            await db.errors.log(
                entity_type="fight",
                entity_id=fight_id,
                url=fight_url,
                error_name="MissingRoundTables",
                description="found 0 of 2 round-by-round tables",
                context=job,
            )
        """
        await self._connection.execute(
            """
            INSERT INTO scrape_error (entity_type, entity_id, url, error_name, description, context)
            VALUES (:entity_type, :entity_id, :url, :error_name, :description, :context)
            """,
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "url": url,
                "error_name": error_name,
                "description": description,
                "context": json.dumps(context) if context is not None else None,
            },
        )
        if commit:
            await self._connection.commit()

    async def mark_resolved(self, error_id: int, *, commit: bool = True) -> None:
        """Call this once an error's entity has been successfully
        re-scraped, so it stops showing up in get_unresolved()."""
        await self.update({"error_id": error_id}, {"resolved": True}, commit=commit)

    # -- reading (this is the "what should I retry?" half) --------------------

    async def get_unresolved(self, entity_type: Optional[str] = None) -> list[dict]:
        """Every error not yet marked resolved, most recent first, as raw
        rows (for reading/reporting). Pass entity_type="fight" (or
        "fighter"/"event") to filter to just one kind of page. For
        actually RE-RUNNING failed jobs, use get_unresolved_jobs()
        instead -- this returns the database rows, not runnable jobs."""
        if entity_type:
            return await self.fetch_all(
                "SELECT * FROM scrape_error WHERE resolved = 0 AND entity_type = :t "
                "ORDER BY occurred_at DESC",
                {"t": entity_type},
            )
        return await self.fetch_all(
            "SELECT * FROM scrape_error WHERE resolved = 0 ORDER BY occurred_at DESC"
        )

    async def get_unresolved_jobs(self, entity_type: Optional[str] = None) -> list[dict]:
        """Every unresolved error that has enough saved context to be
        retried, turned back into runnable job dicts -- ready to hand to
        a scraper's run(jobs_override=...).

        Each returned job has an extra "_error_id" key mixed in (on top
        of whatever the original job had) so that if the retry succeeds,
        the corresponding scrape_error row can be marked resolved
        automatically. Scrapers ignore keys they don't recognize, so this
        extra key doesn't interfere with normal job handling.

        Errors with no saved context (context IS NULL) are skipped here
        -- these are errors logged before this feature existed, or ones
        for entities that were never retryable at the job level (e.g. the
        single events-list page). Use get_unresolved() to see those too.
        """
        if entity_type:
            rows = await self.fetch_all(
                "SELECT error_id, context FROM scrape_error "
                "WHERE resolved = 0 AND entity_type = :t AND context IS NOT NULL "
                "ORDER BY occurred_at DESC",
                {"t": entity_type},
            )
        else:
            rows = await self.fetch_all(
                "SELECT error_id, context FROM scrape_error "
                "WHERE resolved = 0 AND context IS NOT NULL "
                "ORDER BY occurred_at DESC"
            )

        jobs = []
        for row in rows:
            try:
                job = json.loads(row["context"])
            except (TypeError, ValueError):
                continue  # malformed/corrupted context -- skip rather than crash the retry run
            job["_error_id"] = row["error_id"]
            jobs.append(job)
        return jobs

    async def get_unresolved_legacy_jobs(self, entity_type: Optional[str] = None) -> list[dict]:
        """Best-effort recovery for errors logged BEFORE the `context`
        column existed -- those rows only have entity_type/entity_id/url
        to work with, so the job is reconstructed from the shape of the
        URL rather than replayed exactly as it originally ran.

        This is safe (not a guess) for "fighter" errors -- this
        project's own URLs are always either a fighter-index listing
        page or a fighter-details page, and the two are unambiguous from
        the URL alone. A reconstructed "fight" job has event_id=None,
        which still works: parse_fight_page() can now determine its own
        event_id directly from the fight page itself (see
        fight_parser.py). "event" errors aren't reconstructed -- the
        single events-list page has no per-item job to individually
        replay; re-run `--only events` for that instead.
        """
        if entity_type:
            rows = await self.fetch_all(
                "SELECT error_id, entity_type, entity_id, url FROM scrape_error "
                "WHERE resolved = 0 AND context IS NULL AND entity_type = :t "
                "ORDER BY occurred_at DESC",
                {"t": entity_type},
            )
        else:
            rows = await self.fetch_all(
                "SELECT error_id, entity_type, entity_id, url FROM scrape_error "
                "WHERE resolved = 0 AND context IS NULL "
                "ORDER BY occurred_at DESC"
            )

        jobs = []
        for row in rows:
            job = _reconstruct_legacy_job(row["entity_type"], row["entity_id"], row["url"])
            if job is not None:
                job["_error_id"] = row["error_id"]
                jobs.append(job)
        return jobs

    async def get_for_entity(self, entity_type: str, entity_id: str) -> list[dict]:
        """Every error ever logged for one specific event/fighter/fight."""
        return await self.fetch_all(
            "SELECT * FROM scrape_error WHERE entity_type = :t AND entity_id = :id "
            "ORDER BY occurred_at DESC",
            {"t": entity_type, "id": entity_id},
        )

    async def count_unresolved(self) -> int:
        return await self.count(where="resolved = 0")


def _reconstruct_legacy_job(
    entity_type: str, entity_id: Optional[str], url: Optional[str]
) -> Optional[dict]:
    """Rebuilds a runnable job dict purely from the URL's own shape --
    this project's URLs are unambiguous, so this is a reconstruction,
    not a guess:
        .../statistics/fighters?char=X   -> a "letter" job
        .../fighter-details/{id}          -> a "fighter" job
        .../fight-details/{id}            -> a "fight" job (event_id
                                              omitted -- the fight page
                                              itself can supply it)
    Returns None for anything that doesn't match one of these (including
    "event" errors, which have no individually-retryable job)."""
    if not url:
        return None

    if entity_type == "fighter":
        if "statistics/fighters" in url:
            return {
                "type": "letter", "letter": entity_id, "url": url,
                "entity_type": "fighter", "entity_id": entity_id,
            }
        if "fighter-details" in url:
            return {
                "type": "fighter", "fighter_id": entity_id, "fighter_url": url,
                "entity_type": "fighter", "entity_id": entity_id, "url": url,
            }
        return None

    if entity_type == "fight" and "fight-details" in url:
        return {
            "type": "fight", "fight_id": entity_id, "fight_url": url, "event_id": None,
            "entity_type": "fight", "entity_id": entity_id, "url": url,
        }

    return None