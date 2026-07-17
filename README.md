# VGC Reg M-B teambuilder

A database of full 6-Pokemon teams from Pokemon Champions **Regulation M-B** tournaments,
with an include / may include / exclude filter for finding the teams you care about.

**No dependencies.** Python 3 standard library only, no `pip install` of any kind.

## Quick start

```sh
python3 scrape.py --refresh    # build data/teams.json (~10-20 min the first time)
python3 serve.py      # browse at http://localhost:8000
```

## The web browser

`python3 serve.py` opens a page with every Pokemon in the format down the left. **Click a
Pokemon to cycle it** through the three states (right-click cycles backwards):

| state | meaning |
|---|---|
| grey (default) | **may include** — no constraint |
| green | **must include** — only teams that have it |
| red | **must exclude** — only teams that don't |

So the example from the brief — Drampa, but no Farigiraf and no Basculegion — is: click
Drampa once, click Farigiraf twice, click Basculegion twice.

The number next to each Pokemon is how many of the **currently matching** teams use it, so
after you pin Drampa the list re-sorts into "what actually pairs with Drampa". Other controls:
minimum event size, sort by best finish / newest / biggest event, **group identical** (collapses
the same six Pokemon into one row with a pilot count — a fast way to spot the real archetypes),
`show sets` for items/abilities/natures/moves, and `copy paste` for a Showdown-style export.

## The command line

```sh
python3 browse.py --list                                # every Pokemon, by usage
python3 browse.py -i drampa -x farigiraf,basculegion    # the example from the brief
python3 browse.py -i garchomp,whimsicott --sets -n 5    # with movesets
python3 browse.py -i kingambit --archetypes             # group identical rosters
python3 browse.py -i sinistcha --export 1               # Showdown paste of the top hit
python3 browse.py -i incineroar --min-players 64        # only large events
```

`-i` = must include, `-x` = must exclude, `-a` = at least one of. Anything you don't name may
or may not appear. Names are forgiving: `ninetales-alola`, `Alolan Ninetales` and `ninetales`
all work. Filtered searches also print the most common partners of your picks.

## Where the data comes from

[play.limitlesstcg.com](https://play.limitlesstcg.com/tournaments/completed?game=VGC) — the
Limitless tournament platform, which is where Reg M-B is actually being played right now. Note
that `limitlessvgc.com` (the official-events database) has **no M-B events yet**; it is still on
M-A, since M-B post-dates NAIC 2026. The play platform runs ~25 M-B events every few days,
with published teamlists.

The scraper reads four public server-rendered pages: the completed-tournament list, each
tournament's `details` (to confirm the regulation is `M-B`), its `standings` (placement, record
and each player's six Pokemon), and each player's `teamlist` (item, ability, nature, 4 moves —
Champions lists do not publish EVs, so neither do we).

Every request is cached in `.cache/`, so re-running `scrape.py` only downloads what is new.
Requests are rate-limited to 4 per second; please keep it that way.

### scrape.py options

```
--min-players N    skip events smaller than this (default: 8)
--movesets N       movesets for the top N of each event; 'all' or 'none' (default: 8)
--regulation X     a different regulation set, e.g. M-A (default: M-B)
--since DATE       ignore events before YYYY-MM-DD
--refresh          re-download instead of using the cache
```

Movesets are one request per player, which is why only the top 8 of each event get them by
default — those are the finishes worth copying anyway. `--movesets all` fetches every one, and
takes considerably longer. Teams without a downloaded moveset still show their six Pokemon and
link out to the list.

## Files

- `limitless.py` — fetching (cached, rate-limited) + HTML parsing
- `scrape.py` — builds `data/teams.json`
- `browse.py` — command-line filter
- `serve.py` + `web/index.html` — the local web browser
- `data/teams.json` — the database: tournaments, teams, per-Pokemon usage

### Team "strength"

`players / place` — how many players a finish got above. Winning a 128-player event scores 128;
winning an 8-player event scores 8; top-4 of a 128-player event scores 32. It is the default
sort, so the strongest results in the biggest fields float to the top. Field size and placement
are also shown on every card, so you can judge for yourself.
