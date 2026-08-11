"""
fight_repository.py -- every database operation about fights, and only
fights, lives in this file.
"""

from __future__ import annotations

from typing import Optional

from ufc_scraper.database.base_repository import BaseRepository


class FightRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="fight", primary_keys=("fight_id",))

    async def get(self, fight_id: str) -> Optional[dict]:
        return await self.get_by_id(self._single_pk(fight_id))

    async def get_for_event(self, event_id: str) -> list[dict]:
        return await self.fetch_all(
            "SELECT * FROM fight WHERE event_id = :eid", {"eid": event_id}
        )

    async def get_title_fights(self) -> list[dict]:
        return await self.fetch_all("SELECT * FROM fight WHERE title_fight = 1")

    async def get_by_result_status(self, result_status: str) -> list[dict]:
        """result_status is one of 'win' / 'draw' / 'no_contest' / 'unknown'."""
        return await self.fetch_all(
            "SELECT * FROM fight WHERE result_status = :s", {"s": result_status}
        )

    # -- scraping support ----------------------------------------------------

    async def fight_exists(self, fight_id: str) -> bool:
        """True if this fight is already saved. Used to skip work already
        done on a previous (possibly interrupted) run."""
        return await self.exists(self._single_pk(fight_id))

    async def get_all_ids(self) -> set[str]:
        """Every fight_id already saved -- used to seed the in-memory
        dedup set at the start of a run."""
        rows = await self.fetch_all("SELECT fight_id FROM fight")
        return {row["fight_id"] for row in rows}