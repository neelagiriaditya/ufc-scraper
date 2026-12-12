**Sponsored by Cito API: Need a live UFC REST API, fight-night odds, or bulk historical CSVs?**
Real-time UFC & MMA fight stats, fighter records, and 25+ sportsbooks odds (free 30-day sample + REST API): [Cito UFC & MMA Data API](https://citoapi.com/ufc-historical-fight-stats-dataset/?utm_source=kaggle&utm_medium=dataset&utm_campaign=neelagiriaditya)

# UFC Scraper

Scrapes fighter, event, and fight data from [ufcstats.com](http://ufcstats.com) into a local SQLite database, then exports it to CSV — including a ready-to-use `master.csv` for ML work (one row per fight, both fighters' stats, everything from the round-by-round tables summed up).

Every setting lives in one file (`config/config.yaml`) — you should never need to open any Python code to change how this runs.

## Contents

- [Requirements](#requirements)
- [Installation](#installation)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Command-line options](#command-line-options)
- [What gets scraped](#what-gets-scraped)
- [Output](#output)
- [Project structure](#project-structure)
- [Precautions](#precautions)
- [Troubleshooting](#troubleshooting)

---

## Requirements

- [pixi](https://pixi.sh) (handles the Python version and every dependency below — you don't need Python or any packages pre-installed)
- Google Chrome installed (the scraper drives a real Chrome window — see [Precautions](#precautions) for why)
- Windows, macOS, or Linux

## Installation

```bash
git clone https://github.com/neelagiriaditya/ufc-scraper
cd ufc-scraper
pixi install
```

That's it — `pixi install` reads `pyproject.toml`/`pixi.lock` and sets up an isolated environment with the exact dependency versions this project was built and tested against.

## Quick start

```bash
pixi run scrape
```

This will:
1. Create `data/ufc.db` (SQLite) if it doesn't exist yet, and migrate it if you're updating from an older version of this project.
2. Open a real Chrome window (see [why](#precautions)) and scrape everything `config/config.yaml`'s `pipeline` section has turned on.
3. Print a summary of totals when it's done.

To just export whatever's currently in the database to CSV, without scraping anything:

```bash
pixi run export
```

## Configuration

**`config/config.yaml` is the only file you should need to edit.** It's split into sections, each with inline comments explaining every option:

| Section | Controls |
|---|---|
| `database` | Where the `.db` file is saved |
| `scraping` | Concurrency, timeouts, retry behavior |
| `browser` | Headless on/off, minimized on/off, window size, image blocking |
| `urls` | The source site's URL patterns (only touch if the site changes) |
| `pipeline` | Which steps run, and whether to export CSV automatically |
| `logging` | How chatty the console output is |

A few settings worth knowing about specifically:

- **`browser.headless`** — defaults to `false`. ufcstats.com's bot-check currently gets stuck when running headless, so a real (visible) browser window is required for now.
- **`browser.minimized`** — set to `true` if you don't want that window popping up and stealing focus. It still opens for real (Chrome needs that to pass the bot-check) — it just starts minimized.
- **`scraping.concurrency`** — how many browser tabs run at once. Higher is faster but more likely to get rate-limited or blocked. 5 is a reasonable default; consider lowering it if you see a lot of failed jobs.
- **`pipeline.scrape_events`** / **`pipeline.scrape_fighters`** — there's no separate "scrape fights" step. A fighter's own page on ufcstats.com lists their entire fight history — a more complete source than walking the events list — so `scrape_fighters` alone discovers and saves every fight. `scrape_events` only exists to capture each event's location, which no fighter page shows.

## Command-line options

Everything in `config.yaml` has a sensible default, but a few things are more convenient as one-off flags than permanent config changes:

```bash
pixi run scrape --only fighters        # run just one step, ignoring config.yaml's on/off flags for this run
pixi run scrape --concurrency 10       # override concurrency for this run only
pixi run scrape --reset                # drop every table and start completely fresh (destructive)
pixi run scrape --retry-failed         # re-run exactly the jobs that failed last time (see below)
pixi run scrape --export-only          # skip scraping, just export the current database to CSV
pixi run export                        # same as --export-only, as its own dedicated command
pixi run export --output some/folder   # export to a different folder for this run only
```

### Retrying failures

Every failed page load gets logged to a `scrape_error` table in the database — not just printed and forgotten. Run:

```bash
pixi run scrape --retry-failed
```

...and it will re-run exactly the jobs that failed previously (missing/failed fighter pages, fight pages, etc.), marking each one resolved automatically the moment it succeeds. This is much faster than a full re-scrape after a flaky run.

## What gets scraped

Every run walks the ENTIRE alphabetical fighter index and re-visits every fighter's own page — not just fighters/fights added since last time. That's deliberate: a fighter's page is the only place their fight history is discovered, and a fighter who was "done" last run may well have fought again since. Already-saved fights are still skipped (never re-fetched — a finished fight's data doesn't change), so this costs time on the fighter crawl but not on fights that haven't changed. Events are handled separately (see `scrape_events`) and always re-checked against the full completed-events list, so new events are picked up automatically too.

For every fighter on ufcstats.com's alphabetical index:
- Full bio and career stats (height, reach, stance, SLpM, striking accuracy, takedown stats, etc.)
- Every event they've fought at
- Every fight in their history — both fighters, the result (including a distinct `win` / `draw` / `no_contest` / `unknown` status, not just a winner ID), method, round, time, referee, and bonuses awarded
- Full round-by-round stats for each fight where ufcstats.com has them (older, pre-~2008 fights often don't have round tables — this is saved as-is rather than silently dropped; see [Precautions](#precautions))

## Output

**Database:** `data/ufc.db` — a single SQLite file with these tables: `fighter`, `event`, `fight`, `round`, `fighter_bonus`, `scrape_error`.

**CSV export** (`pixi run export`, or automatically if `pipeline.export_csv: true`), written to `data/csv/` by default:
- One CSV per table, exactly as stored
- `master.csv` — one row per fight: the event, both fighters' bios (`r_`/`b_` prefixed), the result, and every round stat **summed across the whole fight** (e.g. `r_total_sig_landed`, `b_total_td_success`, control time converted to `r_total_ctrl_seconds`) — built for feeding straight into an ML pipeline

## Project structure

```
config/
  config.yaml          <- the only file you should need to edit
data/
  ufc.db                (created on first run)
  csv/                   (created by export)
src/ufc_scraper/
  main.py               <- entry point for `pixi run scrape`
  export.py             <- entry point for `pixi run export`
  settings.py           <- reads config.yaml into typed settings
  database/             <- one repository class per table (fighters, events, fights, rounds, bonuses, errors)
  models/               <- pydantic models mirroring each table
  parsers/               <- HTML -> model parsing, no scraping/DB logic
  scrapers/               <- browser automation, one class per scrape step
  exporters/               <- CSV export logic
```

## Precautions
- **A real, visible Chrome window is required.** ufcstats.com's bot-check currently doesn't pass under headless Chrome. Use `browser.minimized: true` in `config.yaml` if you don't want it on screen, but don't expect `headless: true` to work reliably right now.
- **Be reasonable with `scraping.concurrency`.** This hits a single site repeatedly; higher concurrency means more simultaneous requests. Keep it moderate (the default of 5 is a reasonable starting point) to avoid getting rate-limited or blocked, and out of basic courtesy to the site.
- **This project is for personal/research use.** Check ufcstats.com's terms of service and `robots.txt` before scraping at any real scale, and don't redistribute scraped data in ways that would violate their terms.
- **A full scrape takes a long time, every time.** Thousands of fighters, each with their own page plus every fight in their history — expect this to run for hours, not minutes. Every fighter's profile page is re-visited on every run (not just new ones) since that page is the only place a *new* fight of theirs would show up — see [What gets scraped](#what-gets-scraped). Already-saved fights themselves are never re-fetched (a finished fight's stats can't change), so only genuinely new fights cost real time; it's the fighter-index crawl that's unconditional. It's safe to stop (Ctrl+C) and resume later — already-saved fights are skipped on the next run, fighter profiles simply pick back up where the crawl left off.
- **Ctrl+C is safe.** The scraper cleans up the Chrome process and the database connection on interrupt, not just on normal completion.
- **Disk space:** the full dataset (all fighters, all fights, all rounds) is a modest SQLite file (tens of MB), but budget extra space if you also export to CSV, since `master.csv` duplicates a lot of the same data in a wide format.
- **Missing round-by-round stats on older fights is expected, not a bug.** ufcstats.com genuinely doesn't have round tables for a lot of pre-2008-ish fights. These fights are still saved in full (fighters, result, bonuses) — only the `round` table rows are absent for them.

## Troubleshooting

**Chrome window gets stuck on "Checking your browser..."**
Make sure `browser.headless` is `false` in `config.yaml`. Headless mode doesn't currently get past the site's bot-check.

**A Chrome process is still running after I close the terminal / Ctrl+C**
Make sure `psutil` is installed (`pixi add psutil` if it's somehow missing) — it's what lets the scraper find and close every Chrome child process, not just the main one. If you're on an older checkout of this project without that fix, update to the latest `base_scraper.py`.

**`No module named ufc_scraper.export`**
Confirm `src/ufc_scraper/export.py` exists and that the `export` task in `pyproject.toml`/`pixi.toml` points to `python -m ufc_scraper.export`. Run `pixi run python -c "import ufc_scraper; print(ufc_scraper.__file__)"` to confirm pixi can see the package at all.

**A lot of jobs are failing**
Lower `scraping.concurrency` in `config.yaml` — the site may be rate-limiting you. Then run `pixi run scrape --retry-failed` to pick up exactly what failed, once things have calmed down.

**I changed the schema / pulled an update and now something's missing a column**
`create_tables()` runs a small migration step automatically on every startup to add any new columns to an existing database — just run `pixi run scrape` (or `pixi run export`) again and it'll self-update. No manual `ALTER TABLE` needed.
