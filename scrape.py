#!/usr/bin/env python3
"""Build a database of full 6-Pokemon teams from Limitless VGC tournaments.

    python3 scrape.py                    # Regulation M-B, events with 8+ players
    python3 scrape.py --min-players 32   # only bigger events
    python3 scrape.py --movesets all     # movesets for every team, not just top 8
    python3 scrape.py --refresh          # re-download instead of using .cache/

Writes data/teams.json. Runs are incremental: every page is cached on disk, so
re-running only downloads what is new.
"""

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import sys

import limitless as lim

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
    """Walk the completed-tournament list and keep the ones in our regulation."""
    kept, page, empty_pages = [], 1, 0
    while page <= args.max_pages:
        rows = lim.parse_tournament_list(lim.fetch(lim.list_url(page), args.refresh))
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
                    info = lim.parse_details(fut.result())
                except lim.FetchError as exc:
                    log("  ! %s" % exc)
                    continue
                # The details-page format field is often wrong ("Custom format",
                # or a stale prior regulation), so also trust an explicit
                # regulation stated in the tournament title.
                if info["regulation"] != args.regulation and not lim.regulation_in_name(
                    row["name"], args.regulation
                ):
                    continue
                row.update(info)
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
    teams = []
    for i, tour in enumerate(sorted(tournaments, key=lambda t: t["date"], reverse=True), 1):
        try:
            standings = lim.parse_standings(
                lim.fetch(lim.standings_url(tour["id"]), args.refresh)
            )
        except lim.FetchError as exc:
            log("  ! %s" % exc)
            continue

        entries = [s for s in standings if len(s["mons"]) == 6]  # full teams only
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
    return teams


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--regulation", default="M-B", help="regulation set to keep (default: M-B)")
    ap.add_argument("--min-players", type=int, default=8,
                    help="skip events smaller than this (default: 8)")
    ap.add_argument("--movesets", default="8",
                    help="fetch item/ability/nature/moves for the top N of each event; "
                         "'all' or 'none' (default: 8)")
    ap.add_argument("--max-pages", type=int, default=60, help="tournament list pages to walk")
    ap.add_argument("--since", default=None, help="ignore events before YYYY-MM-DD")
    ap.add_argument("--workers", type=int, default=4, help="parallel requests (default: 4)")
    ap.add_argument("--refresh", action="store_true", help="ignore the on-disk cache")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    if args.movesets in ("all", "-1"):
        args.movesets = -1
    elif args.movesets in ("none", "0"):
        args.movesets = 0
    else:
        args.movesets = int(args.movesets)

    log("Collecting Regulation %s tournaments (%d+ players)..." % (args.regulation, args.min_players))
    tournaments = collect_tournaments(args)
    if not tournaments:
        log("No tournaments found. Is Regulation %s spelled right?" % args.regulation)
        return 1

    log("\n%d tournaments. Fetching standings%s...\n"
        % (len(tournaments), " + movesets" if args.movesets else ""))
    teams = collect_teams(tournaments, args)

    pokedex = {}
    for team in teams:
        for slug, name in zip(team["mons"], team["names"]):
            pokedex.setdefault(slug, {"slug": slug, "name": name, "count": 0})["count"] += 1
    for team in teams:
        del team["names"]

    db = {
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "regulation": args.regulation,
        "source": lim.BASE,
        "min_players": args.min_players,
        "pokemon": sorted(pokedex.values(), key=lambda p: (-p["count"], p["name"])),
        "tournaments": {
            t["id"]: {
                "name": t["name"],
                "date": t["date"],
                "organizer": t["organizer"],
                "players": t["players"],
                "platform": t.get("platform"),
                "url": "%s/tournament/%s/standings" % (lim.BASE, t["id"]),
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
