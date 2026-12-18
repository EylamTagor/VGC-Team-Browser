"""Fetching and parsing for Victory Road (victoryroad.pro), the source for
official Play! Pokemon events (Regionals, Internationals, Premier Ball Leagues)
and Victory Road's own online circuit. None of these are on Limitless.

Pure standard library, and it shares limitless.py's fetcher (cache + rate limit).

Pages used (all public):
  victoryroad.pro/<season>-season-calendar/   every major event: date, name,
                                              winner, regulation, link
  victoryroad.pro/<event>/                    "Teams and results": placement,
                                              record, player, six Pokemon and a
                                              VR Pastes link, for the top players
  circuit.victoryroad.pro/tournament/<id>     full standings of a VR Circuit
                                              event, every player with a team
  vrpaste-backend.vercel.app/api/paste/<id>   one team's sets, as JSON (the
                                              endpoint vrpastes.com itself reads)
"""

import datetime as dt
import html
import json
import re

import limitless as lim

SITE = "https://victoryroad.pro"
CIRCUIT = "https://circuit.victoryroad.pro"
PASTE_API = "https://vrpaste-backend.vercel.app/api/paste/%s?lang=english"

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def season_of(regulation):
    """The Play! Pokemon season (named for the year it ends) a regulation is in.

    Seasons run from September to August, so M-D (Dec 2026) is the 2027 season.
    """
    win = lim.REGULATIONS.get(regulation)
    if not win:
        return None
    year, month = int(win["start"][:4]), int(win["start"][5:7])
    return year + 1 if month >= 9 else year


def calendar_url(season):
    return "%s/%d-season-calendar/" % (SITE, season)


def _cells(row):
    return re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)


def _words(cell):
    """Cell text with every tag turned into a space ('<b>M-D</b><br />OTS' -> 'M-D OTS')."""
    return html.unescape(re.sub(r"<[^>]+>", " ", cell)).split()


# Victory Road names a few forms differently from Limitless.
ALIASES = {"maushold-four": "maushold"}


def species_slug(slug):
    """Victory Road species/sprite slug -> Limitless species slug.

    Victory Road often draws the Mega form ('garchomp-mega-z', 'froslass-mega',
    'tatsugiri-droopy-mega'); Limitless, and this database, list the base
    species. The one Mega whose base is a form is Floette: only Eternal Flower
    Floette Mega Evolves.
    """
    base = re.sub(r"-mega(?:-[xyz])?$", "", slug)
    if base == "floette" and base != slug:
        return "floette-eternal"
    return ALIASES.get(base, base)


def _first_date(text):
    """'12–13 Dec 2026' / '30 Oct–2 Nov 2026' / '5 Dec 2026' -> '2026-12-12'."""
    year = re.findall(r"\b(20\d\d)\b", text)
    day = re.search(r"\b(\d{1,2})\b", text)
    month = re.search(r"\b(%s)[a-z]*\b" % "|".join(_MONTHS), text, re.I)
    if not (year and day and month):
        return None
    try:
        return dt.date(int(year[-1]), _MONTHS[month.group(1).lower()], int(day.group(1))).isoformat()
    except ValueError:
        return None


def parse_calendar(page_html, regulation):
    """-> [{name, date, url}] for calendar rows played in `regulation`.

    Rows for events that have not happened yet are included too: whether
    results are out is decided by whether the event page has teams on it.
    """
    out, seen = [], set()
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page_html, re.S):
        raw = _cells(row)
        if len(raw) < 4 or regulation not in _words(raw[-1]):
            continue
        links = re.findall(r'href="([^"]+)"', row)
        url = next((u for u in links if u.startswith(CIRCUIT + "/tournament/")), None) or next(
            (u for u in links
             if u.startswith(SITE + "/") and not re.search(r"regulations|worlds-invites|season-", u)),
            None)
        date = _first_date(" ".join(_words(raw[0])))
        if not url or not date or url in seen:
            continue
        seen.add(url)
        # The event cell is "<flag> <a>Name</a>", sometimes with the venue on
        # a second line: the link text is the name.
        name = re.search(r"<a [^>]*>(.*?)</a>", raw[1], re.S)
        name = lim._text(name.group(1)) if name else " ".join(_words(raw[1]))
        out.append({"name": name, "date": date, "url": url})
    return out


# --- victoryroad.pro event pages ---------------------------------------------

_VR_SPRITE_RE = re.compile(r'gen9-champions/([^."/]+)\.png"[^>]*title="([^"]*)"')
_PASTE_RE = re.compile(r"vrpastes\.com/([A-Za-z0-9]+)")


def parse_event_page(page_html):
    """-> {players, circuit_url, rows:[{place, record, player, mons, names, paste}]}.

    Only the Masters tables: the page's "Teams and results" section, up to the
    separate "Teams and results - Seniors & Juniors" one.
    """
    text = " ".join(_words(re.sub(r"<(script|style).*?</\1>", "", page_html, flags=re.S)))
    # Results pages give "Attendance 189 players"; some only ever show the
    # (sold-out) "Capacity 984 MA + 35 SR + 29 JR". Either way, the first number
    # is the Masters field.
    att = re.search(r"Attendance\s+([\d,]+)", text) or re.search(r"Capacity\s+([\d,]+)", text)
    circuit = re.search(r'href="(%s/tournament/[^"]+)"' % re.escape(CIRCUIT), page_html)
    out = {
        "players": int(att.group(1).replace(",", "")) if att else 0,
        "circuit_url": circuit.group(1) if circuit else None,
        "rows": [],
    }
    start = page_html.find(">Teams and results<")
    if start < 0:
        return out
    end = page_html.find("Teams and results - S", start)
    section = page_html[start:end if end > 0 else len(page_html)]
    for row in re.findall(r"<tr>(.*?)</tr>", section, re.S):
        sprites = _VR_SPRITE_RE.findall(row)
        cells = _cells(row)
        place = re.match(r"\s*(?:<b>)?\s*(\d+)", cells[0]) if cells else None
        if len(sprites) != 6 or not place:
            continue
        flag = next((i for i, c in enumerate(cells) if "flagstyle" in c), 1)
        player_cell = cells[flag + 1] if flag + 1 < len(cells) else ""
        player = re.search(r"<b>(.*?)</b>", player_cell, re.S)
        record = next((lim._text(c) for c in cells[1:flag + 1]
                       if re.fullmatch(r"\d+-\d+(?:-\d+)?", lim._text(c))), None)
        paste = _PASTE_RE.search(row)
        out["rows"].append({
            "place": int(place.group(1)),
            "record": record,
            "player": lim._text(player.group(1) if player else player_cell) or "?",
            "mons": [species_slug(s) for s, _ in sprites],
            "names": [re.sub(r"\s+Mega(?:\s+[XYZ])?$", "", html.unescape(t)) for _, t in sprites],
            "paste": paste.group(1) if paste else None,
        })
    return out


# --- circuit.victoryroad.pro standings ---------------------------------------

_CIRCUIT_ROW_RE = re.compile(r'<tr data-b="([^"]*)"[^>]*>(.*?)</tr>', re.S)
_SLOT_RE = re.compile(r'<img class="mon"[^>]*alt="([^"]*)"')


def parse_circuit(page_html):
    """-> {players, rows:[...]} like parse_event_page, for every player listed."""
    text = " ".join(_words(re.sub(r"<(script|style).*?</\1>", "", page_html, flags=re.S)))
    players = re.search(r"([\d,]+)\s+players", text)
    out = {"players": int(players.group(1).replace(",", "")) if players else 0, "rows": []}
    for search, row in _CIRCUIT_ROW_RE.findall(page_html):
        names = [html.unescape(n) for n in _SLOT_RE.findall(row)]
        place = re.search(r'<td class="c-pos">\s*(\d+)', row)
        if len(names) != 6 or not place:
            continue
        # data-b is the row's search string: "<player> <country> ... <6 slugs>",
        # and its last six words are the team's Limitless-style species slugs.
        player = re.search(r'<span class="jug">(.*?)<button', row, re.S)
        record = re.search(r'<td class="c-rec">(.*?)</td>', row, re.S)
        paste = _PASTE_RE.search(row)
        out["rows"].append({
            "place": int(place.group(1)),
            "record": lim._text(record.group(1)).replace("–", "-") if record else None,
            "player": lim._text(player.group(1)) if player else "?",
            "mons": [species_slug(m) for m in html.unescape(search).split()[-6:]],
            "names": names,
            "paste": paste.group(1) if paste else None,
        })
    return out


# --- VR Pastes -----------------------------------------------------------------


def paste_url(paste_id):
    return "https://www.vrpastes.com/%s" % paste_id


def parse_paste(body):
    """-> [{slug, name, item, ability, nature, moves}] from the paste API's JSON."""
    try:
        data = json.loads(body)
    except ValueError:
        return []
    out = []
    for mon in data.get("teams") or []:
        species = mon.get("species") or mon.get("name") or "?"
        out.append({
            "slug": species_slug(re.sub(r"[^a-z0-9-]+", "-", species.lower()).strip("-")),
            "name": species,
            "item": mon.get("item") or None,
            "ability": mon.get("ability") or None,
            "nature": mon.get("nature") or None,
            "moves": [m for m in mon.get("moves") or [] if m],
        })
    return out


def fetch_paste(paste_id, refresh=False):
    return parse_paste(lim.fetch(PASTE_API % paste_id, refresh))
