"""
bonus_repository.py -- every database operation about fighter_bonus rows
("Fight of the Night", etc.), and only those, lives in this file.
"""

from __future__ import annotations

from ufc_scraper.database.base_repository import BaseRepository


class BonusRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="fighter_bonus", primary_keys=("fight_id", "bonus_type"))

    async def get_for_fight(self, fight_id: str) -> list[str]:
        rows = await self.fetch_all(
            "SELECT bonus_type FROM fighter_bonus WHERE fight_id = :fid", {"fid": fight_id}
        )
        return [row["bonus_type"] for row in rows]