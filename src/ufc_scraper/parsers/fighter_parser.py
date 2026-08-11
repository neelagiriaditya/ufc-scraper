"""
fighter_parser.py -- turns fighter-related HTML into models. Handles two
different pages:

    parse_fighter_list_urls()  -- one letter of the a-z fighter index
                                   (?char=a&page=all) -> every fighter's
                                   profile URL on it.
    parse_fighter_page()        -- one fighter's own profile page -> their
                                   full bio/stats, every event they've
                                   fought at, and a reference to every
                                   fight in their history.
"""

from __future__ import annotations

import re

from ufc_scraper.models import Event
from ufc_scraper.models import Fighter as FighterModel
from ufc_scraper.parsers.base import FighterPageResult, FightReference, id_from_url, make_soup

# Maps a normalized info-box label (lowercased, punctuation stripped) to
# the Fighter model field it fills. Normalizing this way means the exact
# punctuation the site uses ("Str. Acc.:" vs "StrAcc:") doesn't matter.
_NORMALIZE_RE = re.compile(r"[^a-z0-9]")
_FIELD_MAP = {
    "height": "height",
    "weight": "weight_lbs",
    "reach": "reach_inches",
    "stance": "stance",
    "dob": "dob",
    "slpm": "slpm",
    "stracc": "str_acc",
    "sapm": "sapm",
    "strdef": "str_def",
    "tdavg": "td_avg",
    "tdacc": "td_acc",
    "tddef": "td_def",
    "subavg": "sub_avg",
}


def parse_fighter_list_urls(list_html: str) -> list[str]:
    """Every fighter-details URL on a
    statistics/fighters?char=X&page=all listing page. Each row repeats
    the same URL across its First/Last/Nickname columns, so this dedupes
    (order-preserving) down to one URL per fighter."""
    soup = make_soup(list_html)
    hrefs = [
        a["href"]
        for a in soup.select("table.b-statistics__table a.b-link_style_black[href]")
    ]
    return list(dict.fromkeys(hrefs))


def parse_fighter_page(html: str, fighter_id: str) -> FighterPageResult:
    """Parses one fighter-details page into their full profile, every
    event they've fought at, and a reference to every completed fight in
    their history table. An upcoming ("next") fight, if listed, has no
    data-link on its row since the result doesn't exist yet -- the
    selector below naturally excludes it."""
    soup = make_soup(html)
    fighter = _parse_fighter_profile(soup, fighter_id)

    events: dict[str, Event] = {}
    fight_refs: list[FightReference] = []

    rows = soup.select("table.b-fight-details__table_type_event-details tr[data-link]")
    for tr in rows:
        fight_url = tr["data-link"]
        fight_id = id_from_url(fight_url)

        event_link = tr.select_one("a[href*='event-details']")
        if event_link is None:
            continue  # shouldn't happen on a real completed-fight row

        event_id = id_from_url(event_link["href"])
        event_name = event_link.get_text(strip=True)

        date_ps = event_link.find_parent("td").select("p.b-fight-details__table-text")
        event_date = date_ps[1].get_text(strip=True) if len(date_ps) > 1 else None

        events.setdefault(event_id, Event(event_id=event_id, event_name=event_name, date=event_date))
        fight_refs.append(FightReference(fight_id=fight_id, fight_url=fight_url, event_id=event_id))

    return FighterPageResult(fighter=fighter, events=list(events.values()), fight_refs=fight_refs)


def _parse_fighter_profile(soup, fighter_id: str) -> FighterModel:
    """Parses the name/nickname header plus the two info boxes (bio +
    career stats) into a full Fighter model. Raw scraped strings are
    passed straight to the Fighter constructor -- its field validators
    (see models/fighter.py) handle blank tokens, percent signs, unit
    suffixes, and date parsing."""
    name_el = soup.select_one("span.b-content__title-highlight")
    fighter_name = name_el.get_text(strip=True) if name_el else fighter_id

    nickname_el = soup.select_one("p.b-content__Nickname")
    nickname = nickname_el.get_text(strip=True) if nickname_el else None

    fields: dict[str, str] = {}
    for li in soup.select(".b-list__info-box li.b-list__box-list-item"):
        label_el = li.select_one(".b-list__box-item-title")
        if label_el is None:
            continue
        label_text = label_el.get_text(strip=True)
        canonical = _FIELD_MAP.get(_NORMALIZE_RE.sub("", label_text.lower()))
        if canonical is None:
            continue  # e.g. the blank spacer <li> in the stats box's right column
        full_text = li.get_text(" ", strip=True)
        fields[canonical] = full_text[len(label_text):].strip()

    return FighterModel(
        fighter_id=fighter_id,
        fighter_name=fighter_name,
        fighter_nick_name=nickname,
        **fields,
    )