"""
fight_parser.py -- turns one fight-details page into everything that
needs to be saved: the two fighter stubs, the fight result, any bonuses
awarded, and one Round per round fought.

This is the biggest parser because a fight-details page has the most
going on: two "per round" stat tables (one totals, one broken down by
target/position), each repeating a "Round N" header before its one data
row -- see _iter_rounds() below for how those get matched up.
"""

from __future__ import annotations

import re
from typing import Optional

from ufc_scraper.models import Fight, FighterBonus, Round
from ufc_scraper.models import Fighter as FighterModel
from ufc_scraper.parsers.base import FightPageResult, id_from_url, make_soup

# Filename of the icon shown next to the weight class -> bonus name.
# "belt.png" isn't a bonus -- it just marks a title fight, handled
# separately in _parse_fight() below instead of living in this table.
_BONUS_ICONS = {
    "fight.png": "Fight of the Night",
    "perf.png": "Performance of the Night",
    "sub.png": "Submission of the Night",
    "ko.png": "Knockout of the Night",
}

# The fight page's own weight-class text is written for humans, e.g.
# "UFC Women's Strawweight Championship" or "Lightweight Bout" or "UFC
# Interim Featherweight Title Bout" -- every fight in the same division
# should end up as the exact same short string for it to be useful as a
# categorical ML feature, so these words are stripped out.
_WEIGHT_CLASS_NOISE_RE = re.compile(r"\b(UFC|Interim|Title|Championship|Bout)\b", re.IGNORECASE)


def _clean_weight_class(raw_weight_class: str) -> str:
    """'UFC Women's Strawweight Championship' -> "Women's Strawweight"
    'Lightweight Bout' -> 'Lightweight'
    'UFC Interim Featherweight Title Bout' -> 'Featherweight'
    'Catch Weight Bout' -> 'Catch Weight'
    """
    cleaned = _WEIGHT_CLASS_NOISE_RE.sub("", raw_weight_class)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or raw_weight_class  # never return an empty string


def _extract_event_id_from_page(soup) -> Optional[str]:
    """Fight-details pages carry a link back to their own event (a
    header/breadcrumb near the top of the page) -- this reads event_id
    straight from that link, so a fight page can identify its own event
    without depending on the caller passing it in correctly.

    Returns None (never raises) if no such link is found, so
    parse_fight_page() can fall back to whatever event_id it was given
    instead -- this is a defensively-coded best-effort extraction, not a
    hard requirement, precisely because it's not been verified against
    every possible page layout.
    """
    link = soup.select_one("a[href*='event-details']")
    if link is None or not link.get("href"):
        return None
    return id_from_url(link["href"])


def parse_fight_page(html: str, event_id: Optional[str], fight_id: str) -> FightPageResult:
    """Parses one fight-details page. This is the one function anything
    outside this file should call.

    event_id is now optional: the page's own link back to its event (see
    _extract_event_id_from_page above) is tried FIRST and preferred when
    found, since it's the more authoritative source -- it doesn't depend
    on how this fight was discovered. The event_id argument is only a
    fallback for when that link isn't found on the page. Passing
    event_id=None is fine as long as the page has that link; it's a hard
    failure only if NEITHER source can produce one, since a Fight row
    can't exist without it.

    Every section below (fight result, bonuses, rounds) is parsed in its
    own try/except. If one section is missing or malformed on the page
    -- most commonly: no round-by-round tables at all, which is normal
    for older UFC events -- that section is skipped and noted in
    `warnings`, but everything that DID parse successfully is still
    returned and should still be saved. This used to be all-or-nothing:
    a fight with no round tables would raise, and the caller would lose
    the fighters/result/bonuses too, not just the rounds. Only a missing
    pair of fighters is still a hard failure, since a Fight row can't
    exist at all without both corner IDs.
    """
    soup = make_soup(html)
    warnings: list[str] = []

    resolved_event_id = _extract_event_id_from_page(soup) or event_id
    if resolved_event_id is None:
        raise ValueError(
            "could not determine which event this fight belongs to -- not "
            "found on the page, and none was provided"
        )

    # Unrecoverable if this fails -- there is no valid Fight row without
    # both fighters' IDs, so nothing here is caught.
    fighters, winner_id, result_status = _parse_fighters_and_winner(soup)

    try:
        fight = _parse_fight(soup, resolved_event_id, fight_id, fighters, winner_id, result_status)
    except Exception as exc:
        warnings.append(f"fight result details could not be fully parsed: {exc}")
        # Fall back to the bare minimum Fight row -- we still know who
        # fought, who won (or drew/no-contest), even if method/round/time
        # etc. couldn't be read.
        fight = Fight(
            event_id=resolved_event_id,
            fight_id=fight_id,
            r_id=fighters[0].fighter_id,
            b_id=fighters[1].fighter_id,
            winner_id=winner_id,
            result_status=result_status,
        )

    try:
        bonuses = _parse_bonuses(soup, fight_id)
    except Exception as exc:
        warnings.append(f"bonuses could not be parsed: {exc}")
        bonuses = []

    try:
        rounds, round_warning = _parse_rounds(soup, fight_id, fighters)
        if round_warning:
            warnings.append(round_warning)
    except Exception as exc:
        warnings.append(f"round-by-round stats could not be parsed: {exc}")
        rounds = []

    return FightPageResult(
        fighters=fighters, fight=fight, bonuses=bonuses, rounds=rounds, warnings=warnings
    )


# ---------------------------------------------------------------------------
# fighters + winner
# ---------------------------------------------------------------------------

def _parse_fighters_and_winner(soup) -> tuple[list[FighterModel], Optional[str], str]:
    """Returns ([red_corner, blue_corner], winner_fighter_id_or_None, result_status).
    The two person blocks are always in red/blue order, matching the
    corner order used throughout the rest of the page (round tables,
    etc.), so fighters[0] is always the red corner (r_id).

    result_status is one of "win" / "draw" / "no_contest" / "unknown".
    It's read off BOTH corners' status badges together, not just a check
    for "W" on one -- winner_id alone can't distinguish a draw from a
    no-contest from a badge that simply failed to parse, and all three
    are meaningfully different for anyone building a model on this data.
    "unknown" only shows up if the page's badges don't match any of the
    expected patterns, which is worth being able to spot rather than
    silently lumping in with draws.
    """
    persons = soup.select("div.b-fight-details__persons > div.b-fight-details__person")
    if len(persons) != 2:
        raise ValueError(f"expected 2 fighters, found {len(persons)}")

    fighters = []
    statuses: list[str] = []
    for person in persons:
        link = person.select_one("h3.b-fight-details__person-name a")
        fighter_id = id_from_url(link["href"])
        fighter_name = link.get_text(strip=True)

        nickname_el = person.select_one("p.b-fight-details__person-title")
        nickname = nickname_el.get_text(strip=True).strip('"') if nickname_el else None

        fighters.append(
            FighterModel(fighter_id=fighter_id, fighter_name=fighter_name, fighter_nick_name=nickname)
        )

        status_el = person.select_one("i.b-fight-details__person-status")
        statuses.append(status_el.get_text(strip=True).upper() if status_el else "")

    winner_id = None
    result_status = "unknown"

    if "W" in statuses:
        winner_id = fighters[statuses.index("W")].fighter_id
        result_status = "win"
    elif statuses == ["D", "D"]:
        result_status = "draw"
    elif "NC" in statuses:
        result_status = "no_contest"

    return fighters, winner_id, result_status


# ---------------------------------------------------------------------------
# fight result
# ---------------------------------------------------------------------------

def _label_value(item) -> tuple[Optional[str], str]:
    """Splits something like '<i><i class="label">Method:</i> KO/TKO</i>'
    into ("method", "KO/TKO"). Works whether the value sits in its own
    child tag (Method, Referee) or as bare trailing text (Round, Time,
    Details)."""
    label_el = item.select_one(".b-fight-details__label")
    if not label_el:
        return None, item.get_text(strip=True)
    label_text = label_el.get_text(strip=True)
    full_text = item.get_text(" ", strip=True)
    value = full_text[len(label_text):].strip()
    return label_text.rstrip(":").lower(), value


def _parse_fight(
    soup, event_id: str, fight_id: str, fighters: list[FighterModel],
    winner_id: Optional[str], result_status: str,
) -> Fight:
    title_block = soup.select_one("i.b-fight-details__fight-title")
    raw_weight_class = title_block.get_text(strip=True)
    icons = {img["src"].rsplit("/", 1)[-1] for img in title_block.select("img")}
    # Checked against the RAW text (before cleanup strips the word out).
    title_fight = "title" in raw_weight_class.lower() or "belt.png" in icons
    weight_class = _clean_weight_class(raw_weight_class)

    fields: dict[str, str] = {}
    for item in soup.select(
        "p.b-fight-details__text i.b-fight-details__text-item, "
        "p.b-fight-details__text i.b-fight-details__text-item_first"
    ):
        key, value = _label_value(item)
        if key:
            fields[key] = value

    details_p = soup.select("div.b-fight-details__content > p.b-fight-details__text")[-1]
    _, details = _label_value(details_p)

    return Fight(
        event_id=event_id,
        fight_id=fight_id,
        weight_class=weight_class,
        title_fight=title_fight,
        r_id=fighters[0].fighter_id,
        b_id=fighters[1].fighter_id,
        winner_id=winner_id,
        result_status=result_status,
        method=fields.get("method"),
        round=fields.get("round"),
        time=fields.get("time"),
        time_format=fields.get("time format"),
        referee=fields.get("referee"),
        details=details or None,
    )


def _parse_bonuses(soup, fight_id: str) -> list[FighterBonus]:
    title_block = soup.select_one("i.b-fight-details__fight-title")
    bonuses = []
    for img in title_block.select("img"):
        filename = img["src"].rsplit("/", 1)[-1]
        bonus_type = _BONUS_ICONS.get(filename)
        if bonus_type:
            bonuses.append(FighterBonus(fight_id=fight_id, bonus_type=bonus_type))
    return bonuses


# ---------------------------------------------------------------------------
# round-by-round stats
# ---------------------------------------------------------------------------
#
# The page has two "per round" tables (both class js-fight-table): one
# for KD/sig-str/total-str/TD/sub/rev/ctrl, and one for the sig-str
# breakdown by head/body/leg/distance/clinch/ground. Each table repeats
# <thead>Round N</thead><tbody><tr>...one data row...</tr></tbody> for
# every round. Parsed by pairing up "Round N" headers with data rows
# positionally (both lists are in document order) rather than relying on
# strict thead/tbody adjacency -- a bit more forgiving of markup quirks.

def _row_cells(tr) -> list[tuple[Optional[str], Optional[str]]]:
    """A stats <tr> -> one (red_value, blue_value) pair per column,
    skipping the leading fighter-name column."""
    cells = tr.select("td.b-fight-details__table-col")[1:]
    pairs = []
    for cell in cells:
        texts = [p.get_text(strip=True) for p in cell.select("p.b-fight-details__table-text")]
        pairs.append((
            texts[0] if len(texts) > 0 else None,
            texts[1] if len(texts) > 1 else None,
        ))
    return pairs


def _split_of(value: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """'11 of 38' -> ('11', '38')."""
    if not value or " of " not in value:
        return None, None
    landed, attempted = value.split(" of ", 1)
    return landed.strip(), attempted.strip()


def _iter_rounds(table):
    """Yields (round_no, data_tr) for each round in a per-round table."""
    labels = table.select("thead.b-fight-details__table-row_type_head")
    data_rows = table.select("tbody tr.b-fight-details__table-row")
    for label, tr in zip(labels, data_rows):
        round_no = int(re.search(r"\d+", label.get_text()).group())
        yield round_no, tr


def _parse_rounds(soup, fight_id: str, fighters: list[FighterModel]) -> tuple[list[Round], Optional[str]]:
    """Returns (rounds, warning). `warning` is None on a normal parse.

    Older UFC events (roughly pre-2008) genuinely have no round-by-round
    stat tables on ufcstats.com -- there's nothing to scrape, not a bug.
    Rather than treat "0 tables found" as a crash, this returns an empty
    rounds list plus a warning describing exactly what was missing, so
    the fight itself still gets saved and the gap is visible and
    revisitable later (via the scrape_error table) instead of silently
    losing the entire fight."""
    red_id, blue_id = fighters[0].fighter_id, fighters[1].fighter_id

    tables = soup.select("table.js-fight-table")
    if len(tables) != 2:
        return [], (
            f"expected 2 round-by-round tables, found {len(tables)} -- "
            f"this fight likely has no round stats on ufcstats.com (common for older fights)"
        )
    totals_table, sig_str_table = tables

    rounds: dict[int, dict] = {}

    # Table 1: KD, sig str, total str, TD, sub att, rev, ctrl (skips the
    # two percentage columns -- those are derived, not stored).
    for round_no, tr in _iter_rounds(totals_table):
        kd, sig, _sig_pct, tot, td, _td_pct, sub_att, rev, ctrl = _row_cells(tr)
        r_sig, b_sig = _split_of(sig[0]), _split_of(sig[1])
        r_tot, b_tot = _split_of(tot[0]), _split_of(tot[1])
        r_td, b_td = _split_of(td[0]), _split_of(td[1])
        rounds[round_no] = dict(
            fight_id=fight_id, round_no=round_no, r_id=red_id, b_id=blue_id,
            r_kd=kd[0], b_kd=kd[1],
            r_sig_landed=r_sig[0], r_sig_atmp=r_sig[1],
            b_sig_landed=b_sig[0], b_sig_atmp=b_sig[1],
            r_total_str_landed=r_tot[0], r_total_str_atmp=r_tot[1],
            b_total_str_landed=b_tot[0], b_total_str_atmp=b_tot[1],
            r_td_success=r_td[0], r_td_atmp=r_td[1],
            b_td_success=b_td[0], b_td_atmp=b_td[1],
            r_sub_att=sub_att[0], b_sub_att=sub_att[1],
            r_rev=rev[0], b_rev=rev[1],
            r_ctrl=ctrl[0], b_ctrl=ctrl[1],
        )

    # Table 2: sig str broken down by target/position (again skipping the
    # overall sig-str and sig-str% columns, already captured above).
    for round_no, tr in _iter_rounds(sig_str_table):
        _sig, _sig_pct, head, body, leg, dist, clinch, ground = _row_cells(tr)
        r_head, b_head = _split_of(head[0]), _split_of(head[1])
        r_body, b_body = _split_of(body[0]), _split_of(body[1])
        r_leg, b_leg = _split_of(leg[0]), _split_of(leg[1])
        r_dist, b_dist = _split_of(dist[0]), _split_of(dist[1])
        r_clinch, b_clinch = _split_of(clinch[0]), _split_of(clinch[1])
        r_ground, b_ground = _split_of(ground[0]), _split_of(ground[1])
        rounds[round_no].update(
            r_sig_str_landed_head=r_head[0], r_sig_str_atmp_head=r_head[1],
            b_sig_str_landed_head=b_head[0], b_sig_str_atmp_head=b_head[1],
            r_sig_str_landed_body=r_body[0], r_sig_str_atmp_body=r_body[1],
            b_sig_str_landed_body=b_body[0], b_sig_str_atmp_body=b_body[1],
            r_sig_str_landed_leg=r_leg[0], r_sig_str_atmp_leg=r_leg[1],
            b_sig_str_landed_leg=b_leg[0], b_sig_str_atmp_leg=b_leg[1],
            r_sig_str_landed_distance=r_dist[0], r_sig_str_atmp_distance=r_dist[1],
            b_sig_str_landed_distance=b_dist[0], b_sig_str_atmp_distance=b_dist[1],
            r_sig_str_landed_clinch=r_clinch[0], r_sig_str_atmp_clinch=r_clinch[1],
            b_sig_str_landed_clinch=b_clinch[0], b_sig_str_atmp_clinch=b_clinch[1],
            r_sig_str_landed_ground=r_ground[0], r_sig_str_atmp_ground=r_ground[1],
            b_sig_str_landed_ground=b_ground[0], b_sig_str_atmp_ground=b_ground[1],
        )

    return [Round(**rounds[n]) for n in sorted(rounds)], None