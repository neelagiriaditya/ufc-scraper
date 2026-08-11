"""
csv_exporter.py -- turns the database into CSV files.

Two kinds of output, both requested explicitly:

    1. One CSV per table (fighter.csv, event.csv, fight.csv, round.csv,
       fighter_bonus.csv, scrape_error.csv) -- a plain, uncombined dump
       of exactly what's in the database.

    2. master.csv -- one row per fight, with everything about that fight
       joined together: the event it happened at, both fighters' bios,
       the fight's own result, and -- the important part -- every
       round-by-round stat SUMMED UP across all rounds of that fight
       (so "how many significant strikes did the red corner land, total,
       across the whole fight" instead of scattered across N round rows).
       This shape (one wide row per fight, `r_`/`b_` prefixed columns)
       follows the same general style as the well-known UFC datasets on
       Kaggle, which stack a fight's outcome and both fighters' stats
       into a single row for exactly this kind of ML use.

A note on what "aggregated" means here: `r_slpm`, `r_str_acc`, etc. in
master.csv come straight from the `fighter` table -- i.e. that fighter's
CURRENT career numbers as of the last time their profile was scraped,
not a snapshot of what their stats were on the date of this specific
fight. This project's schema only stores one profile per fighter, not a
history of it over time, so a true "stats entering this fight" column
isn't something this data can produce. Every OTHER aggregated column
(total_r_kd, total_r_sig_landed, etc.) is the real, exact total for that
specific fight, summed from the `round` table.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Optional

from ufc_scraper.database import Database
from ufc_scraper.models import ROUND_STAT_FIELDS

# The bio/career-stat columns pulled from the `fighter` table for each
# corner in master.csv. fighter_id is added separately (kept unprefixed
# by this tuple so it can be positioned first for each corner).
_FIGHTER_BIO_FIELDS = (
    "fighter_name", "fighter_nick_name", "height", "weight_lbs", "reach_inches",
    "stance", "dob", "slpm", "str_acc", "sapm", "str_def", "td_avg", "td_acc",
    "td_def", "sub_avg",
)


class CsvExporter:
    """Usage:
        await CsvExporter(db, output_dir).export_all()
    """

    def __init__(self, db: Database, output_dir: Path):
        self.db = db
        self.output_dir = Path(output_dir)

    async def export_all(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        await self.export_tables()
        await self.export_master()

    # =====================================================================
    # one CSV per table
    # =====================================================================

    async def export_tables(self) -> None:
        """Every table gets its own CSV, exactly as stored -- no joining,
        no aggregation. Iterates over the actual repository objects
        (db.fighters, db.events, ...) rather than a hardcoded table-name
        list, so this never drifts out of sync with the database layer."""
        repos = [
            self.db.fighters, self.db.events, self.db.fights,
            self.db.rounds, self.db.bonuses, self.db.errors,
        ]
        for repo in repos:
            rows = await repo.get_all()
            fieldnames = list(rows[0].keys()) if rows else await self._table_columns(repo.table)
            path = self.output_dir / f"{repo.table}.csv"
            _write_csv(path, rows, fieldnames)
            print(f"  [csv] {repo.table}.csv -- {len(rows)} row(s)")

    async def _table_columns(self, table: str) -> list[str]:
        """Column names for a table with zero rows -- so an empty table
        still produces a CSV with a header instead of a blank file."""
        columns = await self.db.fetch_all(f"PRAGMA table_info({table})")
        return [c["name"] for c in columns]

    # =====================================================================
    # master.csv -- one wide row per fight
    # =====================================================================

    async def export_master(self) -> None:
        fights = await self.db.fights.get_all()

        rows = []
        for fight in fights:
            event = await self.db.events.get(fight["event_id"])
            r_fighter = await self.db.fighters.get(fight["r_id"])
            b_fighter = await self.db.fighters.get(fight["b_id"])
            rounds = await self.db.rounds.get_for_fight(fight["fight_id"])
            bonuses = await self.db.bonuses.get_for_fight(fight["fight_id"])
            rows.append(_build_master_row(fight, event, r_fighter, b_fighter, rounds, bonuses))

        path = self.output_dir / "master.csv"
        _write_csv(path, rows, list(rows[0].keys()) if rows else None)
        print(f"  [csv] master.csv -- {len(rows)} row(s)")


# =========================================================================
# building one master.csv row
# =========================================================================

def _build_master_row(
    fight: dict,
    event: Optional[dict],
    r_fighter: Optional[dict],
    b_fighter: Optional[dict],
    rounds: list[dict],
    bonuses: list[str],
) -> dict:
    row = {
        "fight_id": fight["fight_id"],
        "event_id": fight["event_id"],
        "event_name": event["event_name"] if event else None,
        "event_date": event["date"] if event else None,
        "event_location": event["location"] if event else None,
        "weight_class": fight["weight_class"],
        "title_fight": fight["title_fight"],
        "winner_id": fight["winner_id"],
        "result_status": fight["result_status"],
        "method": fight["method"],
        "finish_round": fight["round"],
        "finish_time": fight["time"],
        "time_format": fight["time_format"],
        "referee": fight["referee"],
        "details": fight["details"],
        "bonuses": ", ".join(bonuses) if bonuses else None,
    }

    for corner, fighter in (("r", r_fighter), ("b", b_fighter)):
        row[f"{corner}_fighter_id"] = fighter["fighter_id"] if fighter else None
        for field in _FIGHTER_BIO_FIELDS:
            row[f"{corner}_{field}"] = fighter[field] if fighter else None

    row.update(_aggregate_rounds(rounds))
    return row


def _aggregate_rounds(rounds: list[dict]) -> dict:
    """Sums every stat column in ROUND_STAT_FIELDS across every round of
    one fight, plus total control time (converted from "M:SS" strings to
    a single number of seconds -- much more useful for ML than a string).

    Column naming: "r_kd" (a single round's knockdowns) becomes
    "r_total_kd" (that corner's knockdowns summed across the whole
    fight) -- the "total_" is inserted right after the r_/b_ prefix so
    columns for the same corner still sort/group together.
    """
    totals = {field: 0 for field in ROUND_STAT_FIELDS}
    r_ctrl_seconds = 0
    b_ctrl_seconds = 0

    for rnd in rounds:
        for field in ROUND_STAT_FIELDS:
            value = rnd.get(field)
            if value is not None:
                totals[field] += value
        r_ctrl_seconds += _mmss_to_seconds(rnd.get("r_ctrl"))
        b_ctrl_seconds += _mmss_to_seconds(rnd.get("b_ctrl"))

    aggregated = {
        f"{field[:2]}total_{field[2:]}": value  # "r_kd" -> "r_total_kd"
        for field, value in totals.items()
    }
    aggregated["r_total_ctrl_seconds"] = r_ctrl_seconds
    aggregated["b_total_ctrl_seconds"] = b_ctrl_seconds
    aggregated["rounds_fought"] = len(rounds)
    return aggregated


def _mmss_to_seconds(value: Optional[str]) -> int:
    """'3:24' -> 204. Blank/malformed values count as 0 seconds rather
    than raising, since a badly-formed control time shouldn't stop the
    rest of that fight's row from exporting."""
    if not value or ":" not in value:
        return 0
    minutes, _, seconds = value.partition(":")
    try:
        return int(minutes) * 60 + int(seconds)
    except ValueError:
        return 0


# =========================================================================
# writing
# =========================================================================

def _write_csv(path: Path, rows: list[dict], fieldnames: Optional[list[str]]) -> None:
    if not rows and not fieldnames:
        path.write_text("", encoding="utf-8")
        return

    fieldnames = fieldnames or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)