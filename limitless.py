"""Fetching and parsing for the Limitless VGC tournament platform.

Pure standard library. The pages we need are server-rendered HTML, so we fetch
them with urllib and pull the data out with targeted regexes.

Pages used (all public):
  /tournaments/completed?game=VGC&page=N   list of finished tournaments
  /tournament/<id>/details                 organizer, date, regulation, platform
  /tournament/<id>/standings               placements + each player's 6 Pokemon
  /tournament/<id>/player/<slug>/teamlist  item / ability / nature / 4 moves
"""

import gzip
import hashlib
import html
import os
import re
import threading
import time
import urllib.error
import urllib.request

BASE = "https://play.limitlesstcg.com"
ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(ROOT, ".cache")
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Be a good citizen: no more than one request every MIN_INTERVAL seconds,
# across all threads.
MIN_INTERVAL = 0.25
_rate_lock = threading.Lock()
_last_request = [0.0]


class FetchError(Exception):
    pass


def _throttle():
    with _rate_lock:
        wait = MIN_INTERVAL - (time.time() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.time()


def _cache_path(url):
    key = hashlib.sha1(url.encode()).hexdigest()
    return os.path.join(CACHE_DIR, key + ".html.gz")


def fetch(url, refresh=False, retries=3):
    """GET a URL, caching the body on disk so re-runs are free."""
    path = _cache_path(url)
    if not refresh and os.path.exists(path):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return fh.read()

    last = None
    for attempt in range(retries):
        _throttle()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise FetchError("404 %s" % url) from exc
            last = exc
        except Exception as exc:  # network hiccup, timeout, ...
            last = exc
        time.sleep(1.5 * (attempt + 1))
    else:
        raise FetchError("failed to fetch %s: %s" % (url, last))

    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        fh.write(body)
    os.replace(tmp, path)
    return body


def _text(raw):
    """Strip tags and unescape entities."""
    return html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


# --- parsers ---------------------------------------------------------------

_ROW_RE = re.compile(r"<tr\b[^>]*data-date=.*?</tr>", re.S)
_ATTR_RE = re.compile(r'data-(date|name|organizer|players|winner)="([^"]*)"')
# Tournament ids are usually a 24-char hex ObjectId, but featured events get a
# human-readable slug instead (e.g. /tournament/grandchampionsfestivalencore/).
# Match any id segment, not just hex, or those big featured events get dropped.
_TID_RE = re.compile(r'/tournament/([^/"]+)/')


def parse_tournament_list(page_html):
    """-> [{id, name, date, organizer, players}] from a /tournaments page."""
    out = []
    for row in _ROW_RE.findall(page_html):
        tid = _TID_RE.search(row)
        if not tid:
            continue
        attrs = dict(_ATTR_RE.findall(row))
        out.append(
            {
                "id": tid.group(1),
                "name": html.unescape(attrs.get("name", "")),
                "date": attrs.get("date", "")[:10],
                "organizer": html.unescape(attrs.get("organizer", "")),
                "players": int(attrs.get("players") or 0),
            }
        )
    return out


_FORMAT_RE = re.compile(r'<tr class="format"[^>]*>.*?<td>\s*(?:<[^>]+>)?\s*</td>\s*<td>(.*?)</td>', re.S)
_PLATFORM_RE = re.compile(r'<img class="platform"[^>]*data-tooltip="([^"]*)"')


def parse_details(page_html):
    """-> {regulation, platform} from /tournament/<id>/details.

    `regulation` is e.g. "M-B" (from the row that reads "Regulation Set M-B").
    """
    reg = None
    m = _FORMAT_RE.search(page_html)
    if m:
        label = _text(m.group(1))
        rm = re.search(r"Regulation(?:\s+Set)?\s+([A-Z](?:-[A-Z])?)", label)
        reg = rm.group(1) if rm else (label or None)
    platform = _PLATFORM_RE.search(page_html)
    return {
        "regulation": reg,
        "platform": html.unescape(platform.group(1)) if platform else None,
    }


def regulation_in_name(name, regulation):
    """True if the tournament title explicitly claims `regulation` (e.g. "M-B").

    The details-page format field is unreliable: big community/third-party events
    often register as "Custom format", and many organizers leave it on the prior
    regulation ("M-A") after a new one starts. The real regulation is stated in
    the title, so we trust an explicit title mention. Matches "Reg M-B",
    "Regulation Set M-B", "Champions-MB", "reg MB", "MOBILE/M-B", etc. The
    non-letter lookarounds keep "MB" from matching inside words like "Combat".
    """
    letters = [c for c in regulation.upper() if c.isalpha()]
    if not letters:
        return False
    core = r"[\s.\-]?".join(re.escape(c) for c in letters)
    return bool(re.search(r"(?<![A-Za-z])" + core + r"(?![A-Za-z])", name, re.I))


_STANDING_RE = re.compile(r"<tr data-placing=.*?</tr>", re.S)
_PLACING_RE = re.compile(r'data-placing="(\d+)"')
_PLAYER_RE = re.compile(r'data-name="([^"]*)"')
_SLUG_RE = re.compile(r"/player/([^/\"]+)")
_MON_RE = re.compile(r'/metagame/([^"]+)"[^>]*data-tooltip="([^"]*)"')
_RECORD_RE = re.compile(r'<td class="secondary">\s*(\d+\s*-\s*\d+\s*-\s*\d+)\s*</td>')
_HAS_LIST_RE = re.compile(r"/teamlist")


def parse_standings(page_html):
    """-> [{place, player, slug, mons:[(slug,name)], record, has_list}]."""
    out = []
    for row in _STANDING_RE.findall(page_html):
        mons = [(s, html.unescape(n)) for s, n in _MON_RE.findall(row)]
        if not mons:
            continue  # player never submitted a team
        place = _PLACING_RE.search(row)
        player = _PLAYER_RE.search(row)
        slug = _SLUG_RE.search(row)
        record = _RECORD_RE.search(row)
        out.append(
            {
                "place": int(place.group(1)) if place else 0,
                "player": html.unescape(player.group(1)) if player else "?",
                "slug": slug.group(1) if slug else None,
                "mons": mons,
                "record": re.sub(r"\s+", "", record.group(1)) if record else None,
                "has_list": bool(_HAS_LIST_RE.search(row)),
            }
        )
    return out


_PKMN_RE = re.compile(r'<div class="pkmn">(.*?)</ul>', re.S)
_NAME_RE = re.compile(r'<div class="name">.*?<span>(.*?)</span>', re.S)
_SPRITE_RE = re.compile(r"/pokemon/gen\d/([^.\"]+)\.png")
# Leaf divs only ([^<]* never crosses a tag), so the enclosing
# <div class="details"> wrapper does not shadow the item/ability/nature ones.
_DETAIL_RE = re.compile(r'<div class="(\w+)">([^<]*)</div>')
_MOVE_RE = re.compile(r"<li>(.*?)</li>", re.S)


def parse_teamlist(page_html):
    """-> [{slug, name, item, ability, nature, moves}] or [] if no list."""
    block = re.search(r'<div class="teamlist-pokemon">(.*?)<div class="buttons"', page_html, re.S)
    if not block:
        return []
    out = []
    for chunk in _PKMN_RE.findall(block.group(1)):
        name = _NAME_RE.search(chunk)
        sprite = _SPRITE_RE.search(chunk)
        details = {k: _text(v) for k, v in _DETAIL_RE.findall(chunk)}
        mon = {
            "slug": sprite.group(1) if sprite else None,
            "name": _text(name.group(1)) if name else "?",
            "item": details.get("item") or None,
            "ability": re.sub(r"^Ability:\s*", "", details.get("ability", "")) or None,
            "nature": re.sub(r"\s*Nature$", "", details.get("nature", "")) or None,
            "moves": [_text(mv) for mv in _MOVE_RE.findall(chunk) if _text(mv)],
        }
        # Anything else the site starts showing (EVs, tera, level) is kept as-is.
        for key, val in details.items():
            if key not in ("item", "ability", "nature", "name") and val:
                mon.setdefault("extra", {})[key] = val
        out.append(mon)
    return out


# --- URLs ------------------------------------------------------------------


def list_url(page):
    return "%s/tournaments/completed?game=VGC&page=%d" % (BASE, page)


def details_url(tid):
    return "%s/tournament/%s/details" % (BASE, tid)


def standings_url(tid):
    return "%s/tournament/%s/standings" % (BASE, tid)


def teamlist_url(tid, slug):
    return "%s/tournament/%s/player/%s/teamlist" % (BASE, tid, slug)


def sprite_url(slug):
    return "https://r2.limitlesstcg.net/pokemon/gen9/%s.png" % slug
