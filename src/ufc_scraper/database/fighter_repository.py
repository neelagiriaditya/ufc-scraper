"""
fighter_repository.py -- every database operation about fighters, and
only fighters, lives in this file.
"""

from __future__ import annotations

from typing import Optional

from ufc_scraper.database.base_repository import BaseRepository


class FighterRepository(BaseRepository):
    def __init__(self, connection):
        super().__init__(connection, table="fighter", primary_keys=("fighter_id",))

    # -- basic lookups -----------------------------------------------------

    async def get(self, fighter_id: str) -> Optional[dict]:
        return await self.get_by_id(self._single_pk(fighter_id))

    async def get_all_sorted(self) -> list[dict]:
        return await self.get_all(order_by="fighter_name")

    async def fighter_exists(self, fighter_id: str) -> bool:
        return await self.exists(self._single_pk(fighter_id))

    async def search_by_name(self, query: str) -> list[dict]:
        """Case-insensitive partial match on name or nickname."""
        return await self.fetch_all(
            "SELECT * FROM fighter "
            "WHERE fighter_name LIKE :q OR fighter_nick_name LIKE :q "
            "ORDER BY fighter_name",
            {"q": f"%{query}%"},
        )

    # -- fight history -------------------------------------------------------

    async def get_fights(self, fighter_id: str) -> list[dict]:
        """Every fight this fighter has been in, either corner, most
        recent event first."""
        return await self.fetch_all(
            """
            SELECT fight.*, event.event_name, event.date AS event_date
            FROM fight
            JOIN event ON event.event_id = fight.event_id
            WHERE fight.r_id = :fid OR fight.b_id = :fid
            ORDER BY event.date DESC
            """,
            {"fid": fighter_id},
        )

    async def get_record(self, fighter_id: str) -> dict:
        """Quick win/loss/draw-or-no-contest count, derived from
        fight.winner_id."""
        rows = await self.fetch_all(
            "SELECT winner_id FROM fight WHERE r_id = :fid OR b_id = :fid",
            {"fid": fighter_id},
        )
        wins = sum(1 for r in rows if r["winner_id"] == fighter_id)
        losses = sum(1 for r in rows if r["winner_id"] not in (None, fighter_id))
        draws_or_nc = sum(1 for r in rows if r["winner_id"] is None)
        return {"wins": wins, "losses": losses, "draws_or_nc": draws_or_nc, "total": len(rows)}

    # -- scraping support ----------------------------------------------------

    async def ensure_stub(
        self, fighter_id: str, fighter_name: str, fighter_nick_name: str | None = None
    ) -> None:
        """Inserts a bare-minimum fighter row (id + name only) if one
        doesn't already exist. Safe to call every time a fighter is seen
        on a fight page -- never overwrites a fuller row. Once that
        fighter's own profile page is scraped, call
        insert(full_fighter_model, upsert=True) to fill this stub in."""
        await self._connection.execute(
            "INSERT OR IGNORE INTO fighter (fighter_id, fighter_name, fighter_nick_name) "
            "VALUES (:fighter_id, :fighter_name, :fighter_nick_name)",
            {
                "fighter_id": fighter_id,
                "fighter_name": fighter_name,
                "fighter_nick_name": fighter_nick_name,
            },
        )