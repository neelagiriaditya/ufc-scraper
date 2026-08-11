"""
connection.py -- the "front desk" of the database layer.

This class does NOT know any SQL itself anymore -- that all lives in the
per-table repository files (fighter_repository.py, event_repository.py,
etc.), each built on base_repository.py's shared generic logic.

Database's only jobs are:
    1. Open the one shared connection everyone uses.
    2. Run schema.sql to create tables.
    3. Hand out the five repositories (db.fighters, db.events, db.fights,
       db.rounds, db.bonuses) -- all sharing that one connection.
    4. Provide transaction/commit/rollback, since those apply to the
       whole connection, not to any one table.

Usage:
    async with Database.connect() as db:
        await db.create_tables()

        await db.fighters.insert(my_fighter, upsert=True)
        fighter = await db.fighters.get("abc123")

        await db.events.insert_many(events)

        async with db.transaction():
            await db.fights.insert(fight)
            await db.rounds.insert(round_1)
"""

from __future__ import annotations

import atexit
from pathlib import Path

import aiosqlite

from ufc_scraper.settings import get_settings
from ufc_scraper.database.fighter_repository import FighterRepository
from ufc_scraper.database.event_repository import EventRepository
from ufc_scraper.database.fight_repository import FightRepository
from ufc_scraper.database.round_repository import RoundRepository
from ufc_scraper.database.bonus_repository import BonusRepository
from ufc_scraper.database.error_repository import ErrorRepository

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def _safe_stop_connection(connection: aiosqlite.Connection) -> None:
    """Stops aiosqlite's background worker thread directly.

    aiosqlite runs a dedicated background thread per connection to
    serialize access to the underlying sqlite3 object. That thread is
    created WITHOUT daemon=True (this is aiosqlite's own documented
    behavior -- see omnilib/aiosqlite#299), so if it's never told to
    stop, the whole Python process hangs at exit waiting for it, even
    after the main thread has already finished -- exactly what showed
    up as the terminal staying stuck after Ctrl+C.

    await db.close() normally stops it, but the same KeyboardInterrupt
    gotcha that broke browser cleanup applies here too: Ctrl+C breaking
    out of run_until_complete() can skip right past main.py's
    `finally: await db.close()`, leaving this thread running forever.

    Calling connection.stop() directly (sync, NOT awaited) is what
    actually fixes this. Unlike nodriver's Browser.stop(), aiosqlite's
    version works with or without a live event loop: it just puts a
    "please stop" message onto the connection's internal thread-safe
    queue -- no event loop needed for that -- and the background thread
    picks it up and exits on its own. That's what makes it safe to call
    from atexit specifically.
    """
    try:
        connection.stop()
    except Exception:
        pass


class Database:
    """Opens one connection and exposes one repository per table."""

    def __init__(self, connection: aiosqlite.Connection):
        self._connection = connection

        # One repository per table -- this is the entire public surface
        # most code needs. e.g. db.fighters.get(...), db.fights.insert(...)
        self.fighters = FighterRepository(connection)
        self.events = EventRepository(connection)
        self.fights = FightRepository(connection)
        self.rounds = RoundRepository(connection)
        self.bonuses = BonusRepository(connection)
        self.errors = ErrorRepository(connection)

    # =====================================================================
    # LIFECYCLE
    # =====================================================================

    @classmethod
    def connect(cls) -> "Database._ConnectContext":
        """Opens the database file named in config.yaml, creating its
        parent folder if this is the very first run.

        Returns an object that works BOTH of these ways:

            db = await Database.connect()             # close it yourself later
            async with Database.connect() as db: ...    # closes automatically

        This is deliberately NOT a plain `async def` method. `Database.connect()`
        needs to be usable directly after `async with`, but a coroutine
        object on its own does NOT support that -- only an object with
        __aenter__/__aexit__ does, and you'd have to `await` a coroutine
        first to get anything useful out of it. The small _ConnectContext
        object below is both awaitable AND an async context manager, so
        both call styles work correctly.
        """
        return cls._ConnectContext()

    class _ConnectContext:
        """Returned by Database.connect(). See connect()'s docstring for
        the two ways this can be used."""

        def __init__(self):
            self._db: "Database | None" = None

        async def _open(self) -> "Database":
            db_path = get_settings().database.full_path
            db_path.parent.mkdir(parents=True, exist_ok=True)

            connection = await aiosqlite.connect(db_path)
            connection.row_factory = aiosqlite.Row  # lets repositories return plain dicts
            await connection.execute("PRAGMA foreign_keys = ON")

            # Guaranteed backstop for Ctrl+C -- see _safe_stop_connection's
            # docstring. The normal `await db.close()` path (in close()
            # below) still runs first on any clean shutdown; this only
            # matters when that doesn't get a chance to.
            atexit.register(_safe_stop_connection, connection)

            self._db = Database(connection)
            return self._db

        def __await__(self):
            return self._open().__await__()

        async def __aenter__(self) -> "Database":
            return await self._open()

        async def __aexit__(self, *exc_info) -> None:
            if self._db is not None:
                await self._db.close()

    async def close(self) -> None:
        await self._connection.close()

    async def __aenter__(self) -> "Database":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.close()

    async def commit(self) -> None:
        await self._connection.commit()

    async def rollback(self) -> None:
        await self._connection.rollback()

    class _Transaction:
        """Groups several writes (possibly across different repositories)
        into one atomic unit: if the block raises, everything in it is
        rolled back instead of half-saved.

        Usage:
            async with db.transaction():
                await db.fights.insert(fight)
                await db.rounds.insert(round_1)
                # commits automatically if no exception was raised
        """

        def __init__(self, db: "Database"):
            self._db = db

        async def __aenter__(self):
            return self._db

        async def __aexit__(self, exc_type, exc, tb):
            if exc_type is None:
                await self._db.commit()
            else:
                await self._db.rollback()
            return False  # never swallow the exception

    def transaction(self) -> "Database._Transaction":
        return Database._Transaction(self)

    # =====================================================================
    # SCHEMA
    # =====================================================================

    async def create_tables(self) -> None:
        """Runs schema.sql. Every statement in there is CREATE TABLE/INDEX
        IF NOT EXISTS, so this is always safe to call, even on a database
        that already has data in it."""
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        await self._connection.executescript(schema_sql)
        await self._connection.commit()
        await self._run_migrations()

    async def _run_migrations(self) -> None:
        """Adds any column introduced after a user's database was first
        created. CREATE TABLE IF NOT EXISTS only creates a table if it's
        completely missing -- it can't add a new column to a table that
        already exists from an earlier version of this project. Without
        this, anyone with an existing ufc.db would hit a hard "no such
        column" error the moment a scraper tried to save a row -- this
        keeps an existing database working after a schema change instead
        of requiring anyone to delete it and re-scrape everything."""
        cursor = await self._connection.execute("PRAGMA table_info(fight)")
        existing_columns = {row[1] for row in await cursor.fetchall()}

        if "result_status" not in existing_columns:
            await self._connection.execute(
                "ALTER TABLE fight ADD COLUMN result_status VARCHAR NOT NULL DEFAULT 'unknown'"
            )
            await self._connection.commit()
            print("  [db] migrated: added fight.result_status column")

        cursor = await self._connection.execute("PRAGMA table_info(scrape_error)")
        existing_error_columns = {row[1] for row in await cursor.fetchall()}

        if "context" not in existing_error_columns:
            await self._connection.execute("ALTER TABLE scrape_error ADD COLUMN context VARCHAR")
            await self._connection.commit()
            print("  [db] migrated: added scrape_error.context column")

    async def drop_all_tables(self) -> None:
        """Deletes every table. Destructive -- intended for local testing
        / resetting a scrape from scratch, not normal use."""
        for table in ("round", "fighter_bonus", "fight", "event", "fighter", "scrape_error"):
            await self._connection.execute(f"DROP TABLE IF EXISTS {table}")
        await self._connection.commit()

    # =====================================================================
    # STATS / MAINTENANCE
    # =====================================================================

    async def get_stats(self) -> dict:
        """One-call summary of how much data is in the database -- handy
        for a quick "did the scrape work" sanity check."""
        return {
            "fighters": await self.fighters.count(),
            "events": await self.events.count(),
            "fights": await self.fights.count(),
            "rounds": await self.rounds.count(),
            "bonuses": await self.bonuses.count(),
            "unresolved_errors": await self.errors.count_unresolved(),
        }

    async def vacuum(self) -> None:
        """Reclaims disk space and defragments the database file. Not
        needed often -- fine to run occasionally after a big scrape."""
        await self._connection.execute("VACUUM")

    # =====================================================================
    # RAW SQL ESCAPE HATCH (connection-wide, e.g. joins across many tables)
    # =====================================================================

    async def execute(self, sql: str, params: dict | None = None, *, commit: bool = False) -> None:
        await self._connection.execute(sql, params or {})
        if commit:
            await self.commit()

    async def fetch_one(self, sql: str, params: dict | None = None) -> dict | None:
        cursor = await self._connection.execute(sql, params or {})
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def fetch_all(self, sql: str, params: dict | None = None) -> list[dict]:
        cursor = await self._connection.execute(sql, params or {})
        return [dict(row) for row in await cursor.fetchall()]