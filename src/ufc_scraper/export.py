"""
export.py -- standalone entry point that exports whatever's already in
the database to CSV, without scraping anything.

Run with:
    pixi run export

Useful any time you just want fresh CSV files -- after a scrape, partway
through one, or after manually poking at the database -- without
re-visiting ufcstats.com at all.

This is deliberately a separate file from main.py's scraping pipeline:
exporting never needs a browser, so it runs with plain asyncio.run()
instead of nodriver's patched event loop, and works even on a machine
that hasn't set up Chrome for scraping yet.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from ufc_scraper.database import Database
from ufc_scraper.exporters import CsvExporter
from ufc_scraper.settings import get_settings

logger = logging.getLogger("ufc_scraper")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export the current database to CSV files -- no scraping, no browser."
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Override pipeline.csv_output_path from config.yaml for this run only.",
    )
    return parser.parse_args()


async def run_export(output_override: str | None) -> None:
    settings = get_settings()
    output_dir = Path(output_override) if output_override else settings.pipeline.csv_output_full_path

    db = await Database.connect()
    try:
        # Harmless if the database already exists and is up to date --
        # also ensures anyone exporting right after pulling a code
        # update gets any new column (e.g. fight.result_status) added
        # via the migration step before export reads from it.
        await db.create_tables()

        logger.info("Exporting %s to %s", settings.database.full_path, output_dir)
        await CsvExporter(db, output_dir).export_all()
        logger.info("\nDone.")
    finally:
        await db.close()


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.logging.level, format="%(message)s")

    args = _parse_args()
    asyncio.run(run_export(args.output))


if __name__ == "__main__":
    main()