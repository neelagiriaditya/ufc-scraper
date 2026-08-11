"""
round_repository.py -- every database operation about rounds, and only
rounds, lives in this file.
"""

from __future__ import annotations

from ufc_scraper.database.base_repository import BaseRepository


class RoundRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="round", primary_keys=("fight_id", "round_no"))

    async def get_for_fight(self, fight_id: str) -> list[dict]:
        return await self.fetch_all(
            "SELECT * FROM round WHERE fight_id = :fid ORDER BY round_no",
            {"fid": fight_id},
        )