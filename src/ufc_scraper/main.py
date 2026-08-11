"""
main.py -- the single entry point for the whole scraper.

Run with:
    pixi run scrape

...which pixi.toml defines as `python -m ufc_scraper.main`. This file
runs exactly what config.yaml's `pipeline` section says to run, in
order: create/migrate the database, then events, then fighters, then
(optionally) export to CSV -- each step switched on/off in config.yaml,
no code changes needed to skip one.

A few optional command-line flags are also available for one-off runs
without editing config.yaml every time -- see --help. config.yaml is
still where defaults live; these are just overrides for this run only.
"""

from __future__ import annotations

import argparse
import logging

import nodriver as uc

from ufc_scraper.database import Database
from ufc_scraper.scrapers import EventsScraper, FightersScraper
from ufc_scraper.settings import get_settings

logger = logging.getLogger("ufc_scraper")

# Maps the --only flag's choices to the scraper class that handles them,
# and the config.yaml flag that switches each one on/off by default.
#
# There is no "fights" step here on purpose -- see fighters_scraper.py's
# docstring. ufcstats.com's fighter pages are the more complete source
# of fight history (a fighter's page lists every fight ufcstats.com has
# on record for them; the completed-events list is a narrower slice),
# so FightersScraper is the only fight-discovery step now. EventsScraper
# still runs first, purely to capture event location -- something no
# fighter page shows -- which FightersScraper otherwise fills in with a
# location-less stub.
_PIPELINE_STEPS = {
    "events": ("scrape_events", EventsScraper),
    "fighters": ("scrape_fighters", FightersScraper),
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape UFC stats (ufcstats.com) into a local SQLite database. "
        "Defaults for every setting live in config/config.yaml -- the flags "
        "below are optional overrides for a single run."
    )
    parser.add_argument(
        "--only",
        choices=list(_PIPELINE_STEPS),
        default=None,
        help="Run only this one step, ignoring config.yaml's pipeline on/off "
        "flags for this run (e.g. --only fighters to just refresh fighter profiles).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=None,
        help="Override scraping.concurrency from config.yaml for this run only.",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop every table and start completely fresh before scraping. "
        "Destructive -- all previously scraped data is deleted.",
    )
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Skip scraping entirely and just export the current database "
        "to CSV (see the exporters/ folder). Useful for re-exporting after "
        "manual changes, or without waiting on a full scrape.",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Skip the normal scrape entirely and instead re-run exactly "
        "the jobs that failed on a previous run (see the scrape_error "
        "table / db.errors.get_unresolved_jobs()). Each one that succeeds "
        "this time is automatically marked resolved.",
    )
    return parser.parse_args()


def _configure_logging() -> None:
    """Sets up this file's own status messages (pipeline started, step
    skipped, final totals). The scrapers themselves use plain print()
    for their live per-job progress feed -- that's deliberate, not an
    oversight; print() and logging happily coexist, and per-job chatter
    reads better as a plain feed than as formatted log lines."""
    settings = get_settings()
    logging.basicConfig(level=settings.logging.level, format="%(message)s")


async def run_pipeline(args: argparse.Namespace) -> None:
    settings = get_settings()

    db = await Database.connect()

    try:
        if args.reset:
            logger.warning("--reset passed: dropping all existing tables first...")
            await db.drop_all_tables()

        await db.create_tables()
        logger.info("Database ready at %s", settings.database.full_path)

        if args.export_only:
            await _export_csv(db)
            return

        if args.retry_failed:
            await _retry_failed(db, args.concurrency)
            await _print_summary(db)
            if settings.pipeline.export_csv:
                await _export_csv(db)
            return

        for step_name, (config_flag, scraper_class) in _PIPELINE_STEPS.items():
            should_run = (
                (args.only == step_name)
                if args.only
                else getattr(settings.pipeline, config_flag)
            )

            if not should_run:
                logger.info(
                    "Skipping %s (pipeline.%s is false in config.yaml)",
                    step_name,
                    config_flag,
                )
                continue

            logger.info("\n=== Scraping %s ===", step_name)
            await scraper_class(db).run(concurrency=args.concurrency)

        await _print_summary(db)

        if settings.pipeline.export_csv:
            await _export_csv(db)

    finally:
        await db.close()


async def _retry_failed(db: Database, concurrency: int | None) -> None:
    """Re-runs exactly the jobs that failed on a previous run.

    All three retryable job types ("letter", "fighter", "fight" -- see
    fighters_scraper.py) are handled by FightersScraper.process_job(),
    so one FightersScraper instance covers every retryable failure
    regardless of which step originally logged it. The only error type
    NOT retryable this way is the single events-list page failing (it
    has no per-item job to individually replay) -- re-run
    `--only events` for that instead.

    Combines two sources: jobs with full saved context (exact replays),
    and legacy jobs reconstructed from just entity_type/entity_id/url
    for errors logged before the context column existed.
    """
    jobs = await db.errors.get_unresolved_jobs()
    legacy_jobs = await db.errors.get_unresolved_legacy_jobs()
    all_jobs = jobs + legacy_jobs

    if not all_jobs:
        logger.info("No retryable errors found in scrape_error -- nothing to do.")
        return

    if legacy_jobs:
        logger.info(
            "%s of these were logged before this project saved full retry "
            "context and are being reconstructed from their URL instead.",
            len(legacy_jobs),
        )
    logger.info("\n=== Retrying %s failed job(s) ===", len(all_jobs))
    await FightersScraper(db).run(concurrency=concurrency, jobs_override=all_jobs)


async def _print_summary(db: Database) -> None:
    stats = await db.get_stats()
    logger.info("\n=== Database totals ===")
    for key, value in stats.items():
        logger.info("  %s: %s", key, value)

    unresolved = await db.errors.count_unresolved()
    if unresolved:
        logger.info(
            "\n%s unresolved error(s) logged during this run -- see the "
            "scrape_error table (or db.errors.get_unresolved()) for exactly "
            "what to retry.",
            unresolved,
        )


async def _export_csv(db: Database) -> None:
    """Exports every table to CSV, if pipeline.export_csv is true in
    config.yaml. Kept as its own function so a missing exporters module
    fails with one clear message instead of crashing the whole pipeline
    after everything else already succeeded."""
    try:
        from ufc_scraper.exporters import CsvExporter
    except ImportError:
        logger.warning(
            "\npipeline.export_csv is true in config.yaml, but no CSV "
            "exporter has been added to this project yet -- skipping."
        )
        return

    settings = get_settings()
    logger.info("\n=== Exporting to CSV ===")
    await CsvExporter(db, settings.pipeline.csv_output_full_path).export_all()


def main() -> None:
    _configure_logging()
    args = _parse_args()

    # nodriver needs its own event loop (uc.loop()) rather than plain
    # asyncio.run() -- it patches loop behaviour for talking to Chrome
    # over the DevTools protocol, same as the original scripts this
    # project was built from.
    try:
        uc.loop().run_until_complete(run_pipeline(args))
    except KeyboardInterrupt:
        logger.warning(
            "\nInterrupted. Whatever was already scraped is saved -- "
            "re-run the same command any time to pick up where this left off."
        )


if __name__ == "__main__":
    main()