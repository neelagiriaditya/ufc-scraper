"""
round.py -- one round's worth of stats for both fighters in a fight.
Mirrors the `round` table in schema.sql exactly. Every "landed"/"atmp"
pair here came from a scraped "11 of 38" style cell, already split
before reaching this model (see parsers/fight_parser.py).
"""

from __future__ import annotations

from typing import Optional

from pydantic import field_validator

from ufc_scraper.models.base import ScrapedModel, blank_to_none, extract_number

# Every column below is a plain count (strikes landed, takedowns, etc.)
# and gets the exact same "pull the number out, round it to an int"
# cleanup -- so instead of writing 40 nearly-identical validators, one
# validator is applied to all 40 field names at once.
#
# Public (no leading underscore) on purpose: exporters/csv_exporter.py
# reuses this exact list to know which columns to sum when building the
# master CSV's per-fight totals, so there's one list of "these are the
# round stat columns" instead of two that could quietly drift apart.
ROUND_STAT_FIELDS = (
    "r_kd", "b_kd",
    "r_sig_landed", "r_sig_atmp", "b_sig_landed", "b_sig_atmp",
    "r_total_str_landed", "r_total_str_atmp", "b_total_str_landed", "b_total_str_atmp",
    "r_td_success", "r_td_atmp", "b_td_success", "b_td_atmp",
    "r_sub_att", "b_sub_att", "r_rev", "b_rev",
    "r_sig_str_landed_head", "r_sig_str_atmp_head", "b_sig_str_landed_head", "b_sig_str_atmp_head",
    "r_sig_str_landed_body", "r_sig_str_atmp_body", "b_sig_str_landed_body", "b_sig_str_atmp_body",
    "r_sig_str_landed_leg", "r_sig_str_atmp_leg", "b_sig_str_landed_leg", "b_sig_str_atmp_leg",
    "r_sig_str_landed_distance", "r_sig_str_atmp_distance",
    "b_sig_str_landed_distance", "b_sig_str_atmp_distance",
    "r_sig_str_landed_clinch", "r_sig_str_atmp_clinch",
    "b_sig_str_landed_clinch", "b_sig_str_atmp_clinch",
    "r_sig_str_landed_ground", "r_sig_str_atmp_ground",
    "b_sig_str_landed_ground", "b_sig_str_atmp_ground",
)


class Round(ScrapedModel):
    fight_id: str
    round_no: int
    r_id: str
    b_id: str

    r_kd: Optional[int] = None
    b_kd: Optional[int] = None

    r_sig_landed: Optional[int] = None
    r_sig_atmp: Optional[int] = None
    b_sig_landed: Optional[int] = None
    b_sig_atmp: Optional[int] = None

    r_total_str_landed: Optional[int] = None
    r_total_str_atmp: Optional[int] = None
    b_total_str_landed: Optional[int] = None
    b_total_str_atmp: Optional[int] = None

    r_td_success: Optional[int] = None
    r_td_atmp: Optional[int] = None
    b_td_success: Optional[int] = None
    b_td_atmp: Optional[int] = None

    r_sub_att: Optional[int] = None
    b_sub_att: Optional[int] = None

    r_rev: Optional[int] = None
    b_rev: Optional[int] = None

    r_ctrl: Optional[str] = None          # raw mm:ss control time
    b_ctrl: Optional[str] = None

    r_sig_str_landed_head: Optional[int] = None
    r_sig_str_atmp_head: Optional[int] = None
    b_sig_str_landed_head: Optional[int] = None
    b_sig_str_atmp_head: Optional[int] = None

    r_sig_str_landed_body: Optional[int] = None
    r_sig_str_atmp_body: Optional[int] = None
    b_sig_str_landed_body: Optional[int] = None
    b_sig_str_atmp_body: Optional[int] = None

    r_sig_str_landed_leg: Optional[int] = None
    r_sig_str_atmp_leg: Optional[int] = None
    b_sig_str_landed_leg: Optional[int] = None
    b_sig_str_atmp_leg: Optional[int] = None

    r_sig_str_landed_distance: Optional[int] = None
    r_sig_str_atmp_distance: Optional[int] = None
    b_sig_str_landed_distance: Optional[int] = None
    b_sig_str_atmp_distance: Optional[int] = None

    r_sig_str_landed_clinch: Optional[int] = None
    r_sig_str_atmp_clinch: Optional[int] = None
    b_sig_str_landed_clinch: Optional[int] = None
    b_sig_str_atmp_clinch: Optional[int] = None

    r_sig_str_landed_ground: Optional[int] = None
    r_sig_str_atmp_ground: Optional[int] = None
    b_sig_str_landed_ground: Optional[int] = None
    b_sig_str_atmp_ground: Optional[int] = None

    @field_validator("r_ctrl", "b_ctrl", mode="before")
    @classmethod
    def _clean_ctrl(cls, v):
        return blank_to_none(v)

    @field_validator(*ROUND_STAT_FIELDS, mode="before")
    @classmethod
    def _clean_int_stat(cls, v):
        v = extract_number(v)
        return round(float(v)) if v is not None else None