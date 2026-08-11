"""
settings.py -- loads config/config.yaml and hands out settings to the rest
of the app as typed, validated Python objects.

Why this file exists (single responsibility principle):
    Every other module (database, scrapers, parsers) needs configuration
    values, but none of them should know HOW those values are stored or
    read. This file is the only place that opens config.yaml. Everywhere
    else just does:

        from ufc_scraper.settings import get_settings
        settings = get_settings()
        settings.scraping.concurrency

    If we ever swap YAML for JSON, environment variables, or a database
    table, only this file changes -- nothing else in the app notices.

Why pydantic:
    Same reason the scraped data uses pydantic models (see models/) --
    if the user typos a setting or leaves out a required value, we want
    a clear error message pointing at config.yaml, not a confusing
    KeyError three files deep in a scraper.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

# The project root is 3 levels up from this file:
#   src/ufc_scraper/settings.py -> src/ufc_scraper -> src -> <project root>
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"


# ---------------------------------------------------------------------------
# One class per section of config.yaml -- mirrors the file's structure
# exactly, so it's easy to find where a setting lives.
# ---------------------------------------------------------------------------

class DatabaseSettings(BaseModel):
    path: str

    @property
    def full_path(self) -> Path:
        """config.yaml paths are relative to the project root -- this
        resolves that into an absolute path any module can use directly."""
        return PROJECT_ROOT / self.path


class ScrapingSettings(BaseModel):
    concurrency: int = 5
    tab_recycle_after: int = 150
    page_timeout_seconds: int = 15
    max_retries: int = 4
    retry_delay_seconds: float = 1.0
    round_stats_retry_attempts: int = 3
    worker_startup_stagger_seconds: float = 0.4


class BrowserSettings(BaseModel):
    headless: bool = False
    minimized: bool = False
    window_width: int = 1024
    window_height: int = 768
    block_images: bool = True
    disable_background_features: bool = True


class UrlSettings(BaseModel):
    events_list: str
    fighters_list: str


class PipelineSettings(BaseModel):
    scrape_events: bool = True
    scrape_fighters: bool = True
    export_csv: bool = False
    csv_output_path: str = "data/csv"

    @property
    def csv_output_full_path(self) -> Path:
        return PROJECT_ROOT / self.csv_output_path


class LoggingSettings(BaseModel):
    level: str = "INFO"


class Settings(BaseModel):
    """The full, validated picture of config.yaml. One field per top-level
    section in the file."""
    database: DatabaseSettings
    scraping: ScrapingSettings = Field(default_factory=ScrapingSettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    urls: UrlSettings
    pipeline: PipelineSettings = Field(default_factory=PipelineSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)


# ---------------------------------------------------------------------------
# loader
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Reads config/config.yaml once and caches the result -- every call
    after the first returns the same object instantly instead of
    re-reading and re-parsing the file.

    Raises a clear error (not a stack trace from deep inside yaml/pydantic)
    if the file is missing or malformed, since this is the first thing
    that runs and the most common place for a user typo to surface.
    """
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Could not find config file at {CONFIG_PATH}.\n"
            f"Expected it at: config/config.yaml (relative to the project root)."
        )

    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if raw is None:
        raise ValueError(f"{CONFIG_PATH} is empty.")

    try:
        return Settings(**raw)
    except Exception as exc:
        raise ValueError(
            f"config.yaml has a problem -- please check it:\n{exc}"
        ) from exc