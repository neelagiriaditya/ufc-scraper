"""
event_repository.py -- every database operation about events, and only
events, lives in this file.
"""

from __future__ import annotations

from typing import Optional

from ufc_scraper.database.base_repository import BaseRepository


class EventRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="event", primary_keys=("event_id",))

    async def get(self, event_id: str) -> Optional[dict]:
        return await self.get_by_id(self._single_pk(event_id))

    async def get_all_sorted(self) -> list[dict]:
        """All events, most recent first."""
        return await self.get_all(order_by="date DESC")

    async def event_exists(self, event_id: str) -> bool:
        return await self.exists(self._single_pk(event_id))

    async def search_by_name(self, query: str) -> list[dict]:
        return await self.fetch_all(
            "SELECT * FROM event WHERE event_name LIKE :q ORDER BY date DESC",
            {"q": f"%{query}%"},
        )