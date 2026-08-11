"""
base_scraper.py -- the shared foundation every scraper in this app
builds on.

Before this file existed, fights.py and fighters.py each had their own
copy of: launching a browser, running a pool of worker tabs, retrying a
flaky page load, recycling a tab, and reporting a failure. That's a
classic sign the logic belongs in one shared parent class instead of two
near-identical copies -- so it lives here now, written once.

A subclass (EventsScraper, FightersScraper) only has to
answer two questions:
    1. What jobs do we start with?     -> get_initial_jobs()
    2. What do we do with one job?      -> process_job()
Everything else -- concurrency, tab lifecycle, retrying, and logging
failures to the database instead of just printing them -- is handled
here, once, for all three.

This file also holds `scrape_and_save_fight()`, shared by every place a
fight can be discovered (either corner's fighter page can independently
surface the same fight) -- once a fight's URL is known, loading and
saving it is identical regardless of how it was found, so that logic
lives here once instead of being duplicated.
"""

from __future__ import annotations

import asyncio
import atexit
from abc import ABC, abstractmethod
from collections import defaultdict
from typing import Any

import nodriver as uc

from ufc_scraper.database import Database
from ufc_scraper.settings import get_settings
from ufc_scraper.parsers import parse_fight_page, FightPageResult

# A "job" is just a plain dict passed around the queue. Every job should
# include these three keys so a failure can always be logged usefully,
# regardless of which scraper or job "type" it is:
#   "url"          -- the page this job loads (used for error logging)
#   "entity_type"  -- "event" | "fighter" | "fight", for scrape_error
#   "entity_id"    -- the ID involved, if known (for scrape_error + dedup)
Job = dict[str, Any]


def _safe_stop_browser(browser) -> None:
    """Closes Chrome -- the WHOLE process tree, not just the top PID.

    Two layered problems, both real, both fixed here:

    1. nodriver's own stop() is `asyncio.get_event_loop().create_task(...)`
       -- it needs a live, running event loop just to schedule that task,
       and even then only schedules cleanup rather than performing it.
       After a KeyboardInterrupt breaks out of run_until_complete(), that
       loop is gone, so stop() alone silently accomplishes nothing at
       exactly the moment it's needed most (a known nodriver limitation --
       see ultrafunkamsterdam/undetected-chromedriver discussion #1978).

    2. Chrome is not one process. Launching it starts a whole tree: the
       main browser process, one renderer process per tab, a GPU process,
       a network service process, and more. Terminating only the single
       PID nodriver hands back (browser._process) does NOT terminate its
       children -- on Windows in particular, they're simply orphaned and
       keep running, which is exactly what shows up as a growing pile of
       chrome.exe entries in Task Manager after repeated runs.

    psutil.Process(pid).children(recursive=True) finds the ENTIRE tree,
    so every one of those child processes actually gets closed too, on
    every platform this project supports.
    """
    try:
        browser.stop()
    except Exception:
        pass

    process = getattr(browser, "_process", None)
    pid = getattr(process, "pid", None) if process is not None else None
    if pid is not None:
        _kill_process_tree(pid)


def _kill_process_tree(pid: int) -> None:
    try:
        import psutil
    except ImportError:
        print(
            "  [warning] psutil isn't installed, so only Chrome's main process "
            "could be closed -- child processes (tabs, GPU process, etc.) may "
            "be left running. Run `pixi add psutil` for complete cleanup."
        )
        return

    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return  # already gone -- nothing to do

    procs = [*parent.children(recursive=True), parent]

    # Already in "something went wrong, force it closed" territory by
    # the time this runs (this is the atexit/Ctrl+C backstop) -- kill()
    # directly rather than the gentler terminate()-then-wait-then-kill
    # dance, so shutdown doesn't hang waiting for a grace period nobody
    # asked for.
    for proc in procs:
        try:
            proc.kill()
        except psutil.NoSuchProcess:
            pass

    # kill() alone isn't the end of the story on POSIX systems: a killed
    # process can sit as a zombie (dead, but still listed) until its
    # parent "reaps" it. wait_procs() does that reaping -- on Windows,
    # which has no zombie concept, this is just a quick confirmation
    # check instead. Either way, this is what makes sure the process is
    # actually fully gone, not just killed-but-still-shown.
    psutil.wait_procs(procs, timeout=3)


class BaseScraper(ABC):
    # Subclasses override this with a short name shown in log lines,
    # e.g. "events", "fighters", "fights".
    name: str = "scraper"

    # Subclasses can cap this if running more than N tabs at once would
    # be pointless (EventsScraper only ever has one page to load).
    max_concurrency: int | None = None

    def __init__(self, db: Database):
        self.db = db
        self.settings = get_settings()
        self._queue: asyncio.Queue[Job] = asyncio.Queue()
        self.progress: dict[str, int] = defaultdict(int)

    # =====================================================================
    # what a subclass must implement
    # =====================================================================

    @abstractmethod
    async def get_initial_jobs(self) -> list[Job]:
        """Jobs to put on the queue before any worker starts. Also the
        right place for a subclass to do any one-time setup (e.g.
        loading "already scraped" IDs from the database) since it runs
        once, before workers start pulling from the queue."""
        raise NotImplementedError

    @abstractmethod
    async def process_job(self, tab, job: Job) -> None:
        """Does whatever one job needs: load a page, parse it, save it,
        and/or queue follow-up jobs via `self._queue.put_nowait(...)`."""
        raise NotImplementedError

    # =====================================================================
    # shared run loop
    # =====================================================================

    async def run(
        self, concurrency: int | None = None, jobs_override: list[Job] | None = None
    ) -> dict[str, int]:
        """Runs this scraper to completion. Returns a summary dict of
        whatever counters process_job() incremented via self.progress.

        jobs_override, if given, replaces the normal queue seed with an
        exact list of jobs to run instead -- used by main.py's
        --retry-failed to re-run precisely the jobs that failed
        previously (see db.errors.get_unresolved_jobs()), rather than
        doing a full crawl. get_initial_jobs() is still called either
        way, since for FightersScraper it also does one-time setup
        (loading dedup state) that process_job() depends on regardless
        of where the job queue itself came from.
        """
        concurrency = concurrency or self.settings.scraping.concurrency
        if self.max_concurrency is not None:
            concurrency = min(concurrency, self.max_concurrency)

        browser = await self._launch_browser()
        try:
            default_jobs = await self.get_initial_jobs()
            for job in (jobs_override if jobs_override is not None else default_jobs):
                self._queue.put_nowait(job)

            workers = []
            for worker_id in range(concurrency):
                workers.append(asyncio.create_task(self._worker(worker_id, browser)))
                # Stagger tab creation so we don't hit the site with N
                # simultaneous bot-check passes in the same instant.
                await asyncio.sleep(self.settings.scraping.worker_startup_stagger_seconds)

            await self._queue.join()  # blocks until every job, including ones queued along the way, is done

            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
        finally:
            _safe_stop_browser(browser)

        print(f"\nDone [{self.name}]. {dict(self.progress)}")
        return dict(self.progress)

    # =====================================================================
    # browser setup -- every setting here comes from config.yaml
    # =====================================================================

    async def _launch_browser(self):
        b = self.settings.browser
        args = [f"--window-size={b.window_width},{b.window_height}"]

        if b.block_images:
            args.append("--blink-settings=imagesEnabled=false")

        if b.minimized and not b.headless:
            # A headless browser has no window to minimize -- this only
            # does anything when a real, visible window is being opened
            # (which is the default, since the site's bot-check needs one).
            args.append("--start-minimized")

        if b.disable_background_features:
            # Trims background browser services never needed for
            # scraping (sync, crash reporting, notifications, etc.) --
            # pure memory savings, no behavior change.
            args += [
                "--disable-features=HttpsUpgrades,HttpsFirstModeV2,BackForwardCache",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--disable-extensions",
                "--disable-component-update",
                "--disable-default-apps",
                "--disable-background-networking",
                "--disable-domain-reliability",
                "--disable-breakpad",
                "--disable-hang-monitor",
                "--disable-prompt-on-repost",
                "--disable-popup-blocking",
                "--disable-notifications",
                "--disable-sync",
                "--metrics-recording-only",
                "--mute-audio",
                "--no-first-run",
                "--force-color-profile=srgb",
            ]

        # headless=False by default: the source site's bot-check
        # currently gets stuck when running headless. Controlled by
        # browser.headless in config.yaml if that ever changes.
        browser = await uc.start(headless=b.headless, browser_args=args)

        # Ctrl+C (KeyboardInterrupt) during run_until_complete() can
        # break out of the event loop WITHOUT giving the currently
        # running coroutine a chance to reach its `finally` block --
        # a well-known asyncio gotcha, not specific to this code. Since
        # Chrome is a separate OS process, not just a Python object,
        # skipping that `finally` used to leave it running in the
        # background even after this script exited. atexit.register
        # sidesteps that entirely: it's guaranteed to fire at interpreter
        # shutdown no matter HOW the process is exiting, so the browser
        # gets closed either way. _safe_stop_browser also runs in the
        # normal `finally` below for fast, immediate cleanup on the
        # common path -- atexit is strictly the backstop for the case
        # where that doesn't get a chance to run.
        atexit.register(_safe_stop_browser, browser)
        return browser

    # =====================================================================
    # worker loop
    # =====================================================================

    async def _worker(self, worker_id: int, browser) -> None:
        """Pulls jobs off the shared queue until cancelled. Owns one tab
        for its whole lifetime (recycled periodically, and immediately
        on failure) rather than one tab per job -- opening a fresh tab
        per job would mean paying the site's bot-check cost on every
        single navigation instead of once per worker."""
        tab = await browser.get("about:blank", new_tab=True)
        jobs_on_tab = 0
        try:
            while True:
                job = await self._queue.get()
                failed = False
                try:
                    await self.process_job(tab, job)
                    # If this job came from --retry-failed (see
                    # db.errors.get_unresolved_jobs()), it carries the
                    # error_id it's retrying. Succeeding means that
                    # error is resolved -- no separate manual step needed.
                    error_id = job.get("_error_id")
                    if error_id is not None:
                        await self.db.errors.mark_resolved(error_id)
                except Exception as exc:
                    failed = True
                    await self._log_failure(worker_id, job, exc)
                finally:
                    self._queue.task_done()
                    jobs_on_tab += 1
                    if failed or jobs_on_tab >= self.settings.scraping.tab_recycle_after:
                        try:
                            await tab.close()
                        except Exception:
                            pass  # tab may already be gone if it crashed
                        tab = await browser.get("about:blank", new_tab=True)
                        jobs_on_tab = 0
        finally:
            await tab.close()

    async def _log_failure(self, worker_id: int, job: Job, exc: Exception) -> None:
        """A failed job used to just get printed and forgotten. Now it's
        also saved to scrape_error -- WITH the full job as JSON in
        `context` -- so a later run can find and actually re-run exactly
        this job (via db.errors.get_unresolved_jobs()), not just read
        about it."""
        print(f"  [{self.name} w{worker_id}] FAILED on {job}: {type(exc).__name__}: {exc}")

        old_error_id = job.get("_error_id")
        if old_error_id is not None:
            # This job was itself a retry of an earlier failure. That
            # old row is superseded by the fresh one below -- resolve it
            # now instead of letting two unresolved rows pile up for the
            # same underlying problem.
            await self.db.errors.mark_resolved(old_error_id)

        # Never store a stale _error_id inside the new row's context --
        # get_unresolved_jobs() always stamps the CURRENT row's id onto
        # whatever it hands back, so a leftover old id here would point
        # a future retry's success at the wrong (already-resolved) row.
        clean_job = {k: v for k, v in job.items() if k != "_error_id"}

        await self.db.errors.log(
            entity_type=job.get("entity_type", self.name),
            entity_id=job.get("entity_id"),
            url=job.get("url"),
            error_name=type(exc).__name__,
            description=str(exc),
            context=clean_job,
        )

    # =====================================================================
    # page loading with retry
    # =====================================================================

    async def get_html(self, tab, url: str, wait_selector: str) -> str:
        """Navigates the reused tab to <url>, waits for <wait_selector>,
        and returns the rendered HTML.

        The source site's bot-check occasionally does a further reload
        right after the wait_selector first appears, which invalidates
        whatever DOM node reference we were holding -- surfaces as
        "Could not find node with given id". That's a transient race
        against the page settling, not a real failure, so this retries
        a few times WITHOUT re-navigating (re-navigating would
        re-trigger the bot-check itself)."""
        s = self.settings.scraping
        await tab.get(url)
        last_exc: Exception | None = None
        for _attempt in range(s.max_retries):
            try:
                await tab.select(wait_selector, timeout=s.page_timeout_seconds)
                return await tab.get_content()
            except Exception as exc:
                if "-32000" not in str(exc) and "Could not find node" not in str(exc):
                    raise  # a different failure -- don't mask it, let it propagate
                last_exc = exc
                await asyncio.sleep(s.retry_delay_seconds)
        raise last_exc

    # =====================================================================
    # shared fight-saving logic
    # =====================================================================

    async def _fetch_and_parse_fight(self, tab, job: Job) -> FightPageResult:
        """Loads and parses a fight page, retrying the WHOLE fetch (not
        just the low-level CDP glitch retry inside get_html()) if the
        round-by-round stats come back empty.

        ufcstats.com sometimes serves a fight page showing "Round-by-
        round stats not currently available" even though the stats do
        exist and load fine on a later attempt -- this looks like the
        round-stats section rendering asynchronously, sometimes after
        the rest of the page (including the wait_selector this project
        waits on) is already present. Treating the first empty result as
        final would wrongly record real fights as having no round data.

        Only after round_stats_retry_attempts tries in a row still come
        back with zero rounds is that accepted as the fight genuinely
        having no round data on ufcstats.com -- which IS a real,
        expected case for older, pre-instant-replay-era UFC events.
        """
        attempts = max(1, self.settings.scraping.round_stats_retry_attempts)
        result = None
        for attempt in range(1, attempts + 1):
            html = await self.get_html(
                tab, job["fight_url"], wait_selector="div.b-fight-details__persons"
            )
            result = parse_fight_page(html, job.get("event_id"), job["fight_id"])

            if result.rounds:
                return result  # real round data found -- done

            if attempt < attempts:
                print(
                    f"  [{self.name}] {job['fight_id']}: no round stats yet "
                    f"(attempt {attempt}/{attempts}), retrying..."
                )
                await asyncio.sleep(self.settings.scraping.retry_delay_seconds)

        return result  # exhausted retries -- accept whatever the last attempt found

    async def scrape_and_save_fight(self, tab, job: Job) -> None:
        """Loads one fight-details page and saves everything on it.

        Shared here because a fight is discovered two different ways
        (from either fighter's page independently) but, once its URL is
        known, loading and saving it is exactly the same either way --
        so this is written once instead of being duplicated.

        Expects job to have: fight_id, fight_url, and optionally
        event_id (parse_fight_page() can determine it from the page
        itself if not given -- see fight_parser.py).

        Fight/round/bonus rows use the default insert-or-ignore: once a
        fight is saved, it's left alone on later runs. Fighter profiles
        upsert (see fighters_scraper.py), and scrape_error rows upsert
        per entity (see error_repository.py) -- those are the two
        tables meant to refresh in place; this one isn't.
        """
        result = await self._fetch_and_parse_fight(tab, job)

        async with self.db.transaction():
            for fighter in result.fighters:
                await self.db.fighters.ensure_stub(
                    fighter.fighter_id, fighter.fighter_name, fighter.fighter_nick_name
                )
            await self.db.fights.insert(result.fight)
            for round_ in result.rounds:
                await self.db.rounds.insert(round_)
            for bonus in result.bonuses:
                await self.db.bonuses.insert(bonus)

        # Every single data point that COULD be parsed just got saved
        # above, even if something else on the page was missing (e.g.
        # no round tables). Anything that couldn't be parsed is recorded
        # here instead of silently disappearing, so it's easy to find
        # and retry later via db.errors.get_unresolved("fight").
        for warning in result.warnings:
            await self.db.errors.log(
                entity_type="fight",
                entity_id=job["fight_id"],
                url=job["fight_url"],
                error_name="PartialFightParse",
                description=warning,
            )

        self.progress["fights_saved"] += 1
        print(
            f"  [{self.name}] saved fight {result.fight.r_id} vs {result.fight.b_id} "
            f"({job['fight_id']}) -- {self.progress['fights_saved']} total"
        )