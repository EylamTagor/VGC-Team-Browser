#!/usr/bin/env python3
"""Build a database of full 6-Pokemon teams from Limitless VGC tournaments,
plus the official events (Regionals, Internationals, ...) and Victory Road
Circuit events that Victory Road publishes, which are not on Limitless.

    python3 scrape.py                    # Regulation M-D, events with 8+ players
    python3 scrape.py --min-players 32   # only bigger events
    python3 scrape.py --movesets all     # movesets for every team, not just top 8
    python3 scrape.py --refresh          # re-download instead of using .cache/
    python3 scrape.py --sources limitless   # skip Victory Road

Writes data/teams.json. Runs are incremental: every tournament page is cached
on disk, so re-running only downloads what is new. (The tournament *list* is
always re-read: its pages shift as new events finish.)
"""

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import sys

import limitless as lim
import victoryroad as vr

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "data", "teams.json")


def log(msg):
    sys.stderr.write(msg + "\n")
    sys.stderr.flush()


def strength(place, players):
    """How impressive a finish is: roughly 'how many players you got above'.

    Winning a 128-player event scores 128; winning an 8-player event scores 8;
    top 4 of a 128-player event scores 32. Higher is better.
    """
    if not place or not players:
        return 0.0
    return round(players / place, 2)


def collect_tournaments(args):
    """Walk the completed-tournament list and keep the ones in our regulation.

    Each kept row gets a `basis`: why we think it is in the regulation (see
    limitless.classify). Rows with basis "roster" are still provisional: they
    are only kept if their teams pass limitless.roster_ok in collect_teams.
    """
    kept, page, empty_pages = [], 1, 0
    while page <= args.max_pages:
        # Always fresh: page N of the list holds different events every day.
        rows = lim.parse_tournament_list(lim.fetch(lim.list_url(page), refresh=True))
        if not rows:
            break

        # Field size and date come free with the list, so filter before we spend
        # a request on the details page.
        candidates = [
            r for r in rows
            if r["players"] >= args.min_players and (not args.since or r["date"] >= args.since)
        ]

        found = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(lim.fetch, lim.details_url(r["id"]), args.refresh): r
                for r in candidates
            }
            for fut in concurrent.futures.as_completed(futures):
                row = futures[fut]
                try:
                    page_html = fut.result()
                except lim.FetchError as exc:
                    log("  ! %s" % exc)
                    continue
                info = lim.parse_details(page_html)
                # The details-page format field is often wrong ("Custom format",
                # or a stale prior regulation), so the title, the description and
                # the date window all count too. See limitless.classify.
                basis = lim.classify(row, info, lim.parse_description(page_html), args.regulation)
                if not basis:
                    continue
                row.update(info, basis=basis)
                kept.append(row)
                found += 1

        oldest = min((r["date"] for r in rows), default="")
        log("page %d: %d events, %d in Reg %s (kept %d total, back to %s)"
            % (page, len(rows), found, args.regulation, len(kept), oldest))

        # The list is newest-first and a regulation is a contiguous era, so once
        # we have seen the regulation and then hit two dry pages, we are past it.
        if kept and found == 0:
            empty_pages += 1
            if empty_pages >= 2:
                break
        elif found:
            empty_pages = 0
        if args.since and oldest and oldest < args.since:
            break
        page += 1
    return kept


def collect_teams(tournaments, args):
    teams, accepted = [], []
    for i, tour in enumerate(sorted(tournaments, key=lambda t: t["date"], reverse=True), 1):
        try:
            standings = lim.parse_standings(
                lim.fetch(lim.standings_url(tour["id"]), args.refresh)
            )
        except lim.FetchError as exc:
            log("  ! %s" % exc)
            continue

        entries = [s for s in standings if len(s["mons"]) == 6]  # full teams only

        # An event that never said which regulation it plays is kept only if
        # its teams use Pokemon that did not exist before this regulation.
        if tour["basis"] == "roster" and not lim.roster_ok([[m[0] for m in s["mons"]] for s in entries],
                                                           args.regulation):
            log("[%d/%d] %s -> skipped (no Reg %s Pokemon on its teams)"
                % (i, len(tournaments), tour["name"][:52], args.regulation))
            continue
        accepted.append(tour)

        for s in entries:
            teams.append(
                {
                    "tournament": tour["id"],
                    "place": s["place"],
                    "player": s["player"],
                    "slug": s["slug"],
                    "record": s["record"],
                    "mons": [m[0] for m in s["mons"]],
                    "names": [m[1] for m in s["mons"]],
                    "strength": strength(s["place"], tour["players"]),
                    "sets": None,
                    "list_url": (
                        lim.teamlist_url(tour["id"], s["slug"]) if s["has_list"] and s["slug"] else None
                    ),
                }
            )

        # Movesets cost one request per player, so by default we only pull them
        # for the finishes worth copying: the top N of each event.
        if args.movesets:
            wanted = [
                t for t in teams[-len(entries):]
                if t["list_url"] and (args.movesets < 0 or t["place"] <= args.movesets)
            ]
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(lim.fetch, t["list_url"], args.refresh): t for t in wanted}
                for fut in concurrent.futures.as_completed(futures):
                    try:
                        sets = lim.parse_teamlist(fut.result())
                    except lim.FetchError:
                        continue
                    if len(sets) == 6:
                        futures[fut]["sets"] = sets

        log("[%d/%d] %s (%d players) -> %d teams"
            % (i, len(tournaments), tour["name"][:52], tour["players"], len(entries)))
    return teams, accepted


def _fill_sets(team, sets):
    """Attach a moveset, putting the six slots in the moveset's order."""
    if len(sets) != 6:
        return
    team["sets"] = sets
    if sorted(s["slug"] for s in sets) == sorted(team["mons"]):
        names = dict(zip(team["mons"], team["names"]))
        team["mons"] = [s["slug"] for s in sets]
        team["names"] = [names[m] for m in team["mons"]]


def collect_victoryroad(args):
    """Official and Victory Road events from the Victory Road season calendar.

    -> (tournaments, teams). Events whose teams are not published yet (or that
    never publish them, like the online Global Challenges) are skipped; they are
    picked up by a later run once their results page has teams on it.
    """
    season = vr.season_of(args.regulation)
    if not season:
        log("Victory Road: no dates for Regulation %s in limitless.REGULATIONS, skipping."
            % args.regulation)
        return [], []
    try:
        calendar = lim.fetch(vr.calendar_url(season), refresh=True)
    except lim.FetchError as exc:
        log("Victory Road: %s" % exc)
        return [], []

    # The calendar labels each event with its regulation, and that label is
    # right, so no date window here: official events can lag a new set (the
    # Las Vegas Regional was M-C three days into M-D). Only an explicit
    # --since applies.
    today = dt.date.today().isoformat()
    events = [
        e for e in vr.parse_calendar(calendar, args.regulation)
        if e["date"] <= today and (not args.since_given or e["date"] >= args.since)
    ]
    log("Victory Road: %d Reg %s events in the %d calendar so far."
        % (len(events), args.regulation, season))

    tournaments, teams = [], []
    for ev in sorted(events, key=lambda e: e["date"], reverse=True):
        circuit = ev["url"] if ev["url"].startswith(vr.CIRCUIT) else None
        try:
            # Always fresh: results are added to these pages after the event.
            if circuit:
                result = vr.parse_circuit(lim.fetch(circuit, refresh=True))
            else:
                result = vr.parse_event_page(lim.fetch(ev["url"], refresh=True))
                circuit = result["circuit_url"]
                if circuit:  # a VR Circuit event: its circuit page has the whole field
                    full = vr.parse_circuit(lim.fetch(circuit, refresh=True))
                    if len(full["rows"]) >= len(result["rows"]):
                        result = full
        except lim.FetchError as exc:
            log("  ! %s" % exc)
            continue
        if not result["rows"]:
            log("  %s (%s): no teams published yet" % (ev["name"], ev["date"]))
            continue

        tid = ev["url"].rstrip("/").rsplit("/", 1)[-1]
        tid = tid if tid.startswith("vr") else "vr-" + tid
        players = max(result["players"], len(result["rows"]))
        tournaments.append({
            "id": tid,
            "name": ev["name"],
            "date": ev["date"],
            "organizer": "Victory Road" if circuit else "Play! Pokémon",
            "players": players,
            "platform": "Online" if circuit else "In person",
            "basis": "victoryroad",
            "url": ev["url"],
        })
        event_teams = []
        for row in result["rows"]:
            event_teams.append({
                "tournament": tid,
                "place": row["place"],
                "player": row["player"],
                "slug": "%d-%s" % (row["place"], re.sub(r"\W+", "-", row["player"].lower()).strip("-")),
                "record": row["record"],
                "mons": row["mons"],
                "names": row["names"],
                "strength": strength(row["place"], players),
                "sets": None,
                "list_url": vr.paste_url(row["paste"]) if row["paste"] else None,
            })

        if args.movesets:
            wanted = [
                (t, row["paste"]) for t, row in zip(event_teams, result["rows"])
                if row["paste"] and (args.movesets < 0 or t["place"] <= args.movesets)
            ]
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = {pool.submit(vr.fetch_paste, pid, args.refresh): t for t, pid in wanted}
                for fut in concurrent.futures.as_completed(futures):
                    try:
                        _fill_sets(futures[fut], fut.result())
                    except lim.FetchError:
                        continue

        teams.extend(event_teams)
        log("  %s (%s, %d players) -> %d teams" % (ev["name"], ev["date"], players, len(event_teams)))
    return tournaments, teams


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regulation", default="M-D", help="regulation set to keep (default: M-D)")
    ap.add_argument("--min-players", type=int, default=8,
                    help="skip events smaller than this (default: 8)")
    ap.add_argument("--movesets", default="8",
                    help="fetch item/ability/nature/moves for the top N of each event; "
                         "'all' or 'none' (default: 8)")
    ap.add_argument("--max-pages", type=int, default=60, help="tournament list pages to walk")
    ap.add_argument("--since", default=None,
                    help="ignore events before YYYY-MM-DD (default: the regulation's start date)")
    ap.add_argument("--workers", type=int, default=4, help="parallel requests (default: 4)")
    ap.add_argument("--refresh", action="store_true", help="ignore the on-disk cache")
    ap.add_argument("--sources", default="limitless,victoryroad",
                    help="comma-separated: limitless, victoryroad (default: both)")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    if args.movesets in ("all", "-1"):
        args.movesets = -1
    elif args.movesets in ("none", "0"):
        args.movesets = 0
    else:
        args.movesets = int(args.movesets)

    args.regulation = args.regulation.upper()
    args.since_given = bool(args.since)
    window = lim.REGULATIONS.get(args.regulation)
    if window and not args.since:
        args.since = window["start"]
    if not window:
        log("Note: Regulation %s has no known dates in limitless.REGULATIONS, so events are "
            "matched by their title, format and description only." % args.regulation)

    sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
    tournaments, teams = [], []
    if "limitless" in sources:
        log("Collecting Regulation %s tournaments from Limitless (%d+ players%s)..."
            % (args.regulation, args.min_players, ", since " + args.since if args.since else ""))
        found = collect_tournaments(args)
        log("\n%d tournaments. Fetching standings%s...\n"
            % (len(found), " + movesets" if args.movesets else ""))
        teams, tournaments = collect_teams(found, args)
    if "victoryroad" in sources:
        log("\nCollecting Regulation %s events from Victory Road..." % args.regulation)
        vr_tours, vr_teams = collect_victoryroad(args)
        tournaments += vr_tours
        teams += vr_teams
    if not tournaments:
        log("No tournaments found. Is Regulation %s spelled right?" % args.regulation)
        return 1

    pokedex = {}
    for team in teams:
        for slug, name in zip(team["mons"], team["names"]):
            pokedex.setdefault(slug, {"slug": slug, "name": name, "count": 0})["count"] += 1
    for team in teams:
        del team["names"]

    db = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "regulation": args.regulation,
        "source": [lim.BASE] + ([vr.SITE] if "victoryroad" in sources else []),
        "min_players": args.min_players,
        "pokemon": sorted(pokedex.values(), key=lambda p: (-p["count"], p["name"])),
        "tournaments": {
            t["id"]: {
                "name": t["name"],
                "date": t["date"],
                "organizer": t["organizer"],
                "players": t["players"],
                "platform": t.get("platform"),
                "basis": t.get("basis"),
                "url": t.get("url") or "%s/tournament/%s/standings" % (lim.BASE, t["id"]),
            }
            for t in tournaments
        },
        "teams": sorted(teams, key=lambda t: -t["strength"]),
    }

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(db, fh, ensure_ascii=False, separators=(",", ":"))

    with_sets = sum(1 for t in teams if t["sets"])
    log("\nWrote %s" % os.path.relpath(args.out, ROOT))
    log("  %d teams from %d tournaments, %d distinct Pokemon, %d teams with movesets"
        % (len(teams), len(tournaments), len(pokedex), with_sets))
    return 0


if __name__ == "__main__":
    sys.exit(main())
