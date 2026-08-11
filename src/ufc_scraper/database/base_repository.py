"""
base_repository.py -- the generic, reusable half of every repository.

Why a base class instead of one big Database class with every method on
it: each table (fighter, event, fight...) gets its OWN small repository
file, and all of them share this one parent for the boring, repeated
stuff (insert/update/delete/count/exists). This is the classic "Don't
Repeat Yourself" + single-responsibility combo:

    BaseRepository      -- knows how to talk to ANY table generically
    FighterRepository    -- knows fighter-specific questions
    EventRepository       -- knows event-specific questions
    ...

If you need a new fighter-only query next month, you open
fighter_repository.py and add one small method -- you never touch this
file, and you never touch any other repository.
"""

from __future__ import annotations

from typing import Any, Optional, Protocol

import aiosqlite


class Row(Protocol):
    """Anything that can turn itself into a dict of column -> value.
    Every model in models/ satisfies this automatically."""

    def to_row(self) -> dict[str, Any]: ...


class BaseRepository:
    """Generic CRUD for one table. Subclasses set `table` and
    `primary_keys` and inherit everything else for free."""

    def __init__(self, connection: aiosqlite.Connection, *, table: str, primary_keys: tuple[str, ...]):
        self._connection = connection
        self.table = table
        self.primary_keys = primary_keys

    # -- internal helper ---------------------------------------------------

    def _single_pk(self, value: Any) -> dict[str, Any]:
        """Turns a single ID value into the {column: value} dict the
        generic methods expect. Only works for tables with exactly one
        primary-key column (fighter, event, fight) -- tables with a
        composite key (round, fighter_bonus) build their dict manually."""
        if len(self.primary_keys) != 1:
            raise ValueError(
                f"{self.table} has a composite primary key {self.primary_keys}; "
                f"pass a full dict instead of a single value."
            )
        return {self.primary_keys[0]: value}

    # -- generic writes ------------------------------------------------------

    async def insert(self, row: Row, *, upsert: bool = False) -> None:
        """Inserts one validated row (any model with `.to_row()`).

        - upsert=False (default): INSERT OR IGNORE -- skip silently if the
          primary key already exists.
        - upsert=True: overwrite the existing row's other columns with
          these new values (used e.g. to fill in a full fighter profile
          on top of a bare-bones stub).

        Does NOT commit -- wrap related inserts in `db.transaction()` or
        call `db.commit()` once you're done.
        """
        data = row.to_row()
        columns = list(data.keys())
        column_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)
        updatable_columns = [c for c in columns if c not in self.primary_keys]

        if not upsert or not updatable_columns:
            sql = f"INSERT OR IGNORE INTO {self.table} ({column_list}) VALUES ({placeholders})"
        else:
            conflict_target = ", ".join(self.primary_keys)
            set_clause = ", ".join(f"{c} = excluded.{c}" for c in updatable_columns)
            sql = (
                f"INSERT INTO {self.table} ({column_list}) VALUES ({placeholders}) "
                f"ON CONFLICT({conflict_target}) DO UPDATE SET {set_clause}"
            )

        await self._connection.execute(sql, data)

    async def insert_many(self, rows: list[Row], *, commit: bool = True) -> None:
        """Bulk insert-or-ignore -- much faster than looping insert() one
        row at a time for a big batch."""
        if not rows:
            return

        data_rows = [r.to_row() for r in rows]
        columns = list(data_rows[0].keys())
        column_list = ", ".join(columns)
        placeholders = ", ".join(f":{c}" for c in columns)

        sql = f"INSERT OR IGNORE INTO {self.table} ({column_list}) VALUES ({placeholders})"
        await self._connection.executemany(sql, data_rows)
        if commit:
            await self._connection.commit()

    async def update(self, pk_values: dict[str, Any], changes: dict[str, Any], *, commit: bool = True) -> None:
        """Updates specific columns on one row, identified by primary key."""
        if not changes:
            return
        set_clause = ", ".join(f"{c} = :{c}" for c in changes)
        where_clause = " AND ".join(f"{c} = :pk_{c}" for c in pk_values)
        params = {**changes, **{f"pk_{k}": v for k, v in pk_values.items()}}

        sql = f"UPDATE {self.table} SET {set_clause} WHERE {where_clause}"
        await self._connection.execute(sql, params)
        if commit:
            await self._connection.commit()

    async def delete(self, pk_values: dict[str, Any], *, commit: bool = True) -> None:
        """Deletes one row by primary key."""
        where_clause = " AND ".join(f"{c} = :{c}" for c in pk_values)
        sql = f"DELETE FROM {self.table} WHERE {where_clause}"
        await self._connection.execute(sql, pk_values)
        if commit:
            await self._connection.commit()

    # -- generic reads ---------------------------------------------------

    async def get_by_id(self, pk_values: dict[str, Any]) -> Optional[dict]:
        """Fetches one row by primary key, as a plain dict (or None)."""
        where_clause = " AND ".join(f"{c} = :{c}" for c in pk_values)
        cursor = await self._connection.execute(
            f"SELECT * FROM {self.table} WHERE {where_clause}", pk_values
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_all(self, *, order_by: str | None = None) -> list[dict]:
        """Every row in this table, as a list of plain dicts."""
        sql = f"SELECT * FROM {self.table}"
        if order_by:
            sql += f" ORDER BY {order_by}"
        cursor = await self._connection.execute(sql)
        return [dict(row) for row in await cursor.fetchall()]

    async def exists(self, pk_values: dict[str, Any]) -> bool:
        """True if a row with this primary key exists."""
        where_clause = " AND ".join(f"{c} = :{c}" for c in pk_values)
        cursor = await self._connection.execute(
            f"SELECT 1 FROM {self.table} WHERE {where_clause}", pk_values
        )
        return await cursor.fetchone() is not None

    async def count(self, *, where: str | None = None, params: dict | None = None) -> int:
        """Row count, optionally filtered.
        Example: await fights.count(where="title_fight = 1")"""
        sql = f"SELECT COUNT(*) FROM {self.table}"
        if where:
            sql += f" WHERE {where}"
        cursor = await self._connection.execute(sql, params or {})
        row = await cursor.fetchone()
        return row[0]

    # -- escape hatch, scoped to this table's connection -------------------

    async def fetch_one(self, sql: str, params: dict | None = None) -> Optional[dict]:
        cursor = await self._connection.execute(sql, params or {})
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def fetch_all(self, sql: str, params: dict | None = None) -> list[dict]:
        cursor = await self._connection.execute(sql, params or {})
        return [dict(row) for row in await cursor.fetchall()]