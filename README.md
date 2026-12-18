# VGC Reg M-D teambuilder

A database of full 6-Pokemon teams from Pokemon Champions **Regulation M-D** tournaments
(2 Dec 2026 – 3 Mar 2027),
with an include / may include / exclude filter for finding the teams you care about.

**No dependencies.** Python 3 standard library only, no `pip install` of any kind.

## Quick start

```sh
python3 scrape.py     # build data/teams.json (~10-20 min the first time)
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
**events** (all / Limitless / official + VR events from Victory Road), minimum event size, sort
by best finish / newest / biggest event, **group identical** (collapses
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
python3 browse.py -i heatran --source victoryroad       # only official + VR Circuit events
```

`-i` = must include, `-x` = must exclude, `-a` = at least one of. Anything you don't name may
or may not appear. Names are forgiving: `ninetales-alola`, `Alolan Ninetales` and `ninetales`
all work. Filtered searches also print the most common partners of your picks.

## Where the data comes from

Two sources, merged into one database:

- **Limitless** (below): the community tournaments, ~25 every couple of days.
- **[Victory Road](https://victoryroad.pro/2027-season-calendar/)**: the official Play! Pokemon
  events (Regionals, Special Championships, Internationals, Premier Ball Leagues) and Victory
  Road's own online circuit, none of which run on Limitless. `victoryroad.py` reads the season
  calendar, keeps the events it labels with the regulation, and reads each event's "Teams and
  results" (Masters top cut + Phase 2 Swiss) or, for VR Circuit events, the full standings on
  circuit.victoryroad.pro. Movesets come from the event's VR Pastes. Events whose teams are not
  up yet are skipped and picked up by a later run; the online Global Challenges never publish
  teams. These teams carry an organizer tag in the browser.

### Limitless

[play.limitlesstcg.com](https://play.limitlesstcg.com/tournaments/completed?game=VGC) — the
Limitless tournament platform, which runs ~25 Champions events every couple of days, with
published teamlists.

The scraper reads four public server-rendered pages: the completed-tournament list, each
tournament's `details` (format, date, description), its `standings` (placement, record and each
player's six Pokemon), and each player's `teamlist` (item, ability, nature, 4 moves — Champions
lists do not publish EVs, so neither do we).

### Which events count as M-D

Limitless's format field cannot be trusted. It had no "Regulation Set M-D" option when M-D started,
so organizers pick "Custom format" or leave "Regulation Set M-C" (or even M-B) selected. So an
event counts if it falls inside the regulation's dates (in `limitless.REGULATIONS`) and:

1. its format field says M-D, or its **title** does ("Reg M-D", "|MD|", "M/D", "Champions-MD"), or
2. its **description** does ("This tournament uses Regulation M–D rules"), or
3. it says nothing at all, but at least 25% of its teams use a Pokemon that is new in M-D
   (Heatran, the Regis, Latias/Latios, Tatsugiri, Dondozo, …). M-D events run 55–90%;
   leftover M-C practice events run near 10%.

Variant formats built on M-D (banlist, off-meta, draft, monotype, 3v3, throwback, ...) are left
out by their titles. Each tournament in `teams.json` records the rule that admitted it as
`basis` (`format`, `title`, `description` or `roster`).

Every tournament page is cached in `.cache/`, so re-running `scrape.py` only downloads what is
new. (The tournament *list* is always re-read, since its pages shift as events finish.)
Requests are rate-limited to 4 per second; please keep it that way.

When a new regulation starts, add it to `REGULATIONS` in `limitless.py` (dates, plus the
species it adds) and run `python3 scrape.py --regulation M-E`. The page and the CLI take the
regulation from the data file. The previous Reg M-B database is kept in `data/teams-M-B.json`.

### scrape.py options

```
--min-players N    skip events smaller than this (default: 8)
--movesets N       movesets for the top N of each event; 'all' or 'none' (default: 8)
--regulation X     a different regulation set, e.g. M-C (default: M-D)
--since DATE       ignore events before YYYY-MM-DD (default: the regulation's start date)
--refresh          re-download instead of using the cache
--sources LIST     limitless, victoryroad, or both (default: limitless,victoryroad)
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
