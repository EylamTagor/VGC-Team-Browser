#!/usr/bin/env python3
"""Search the team database from the command line.

    python3 browse.py --list                              every Pokemon, by usage
    python3 browse.py -i drampa -x farigiraf,basculegion  the example from the brief
    python3 browse.py -i garchomp --sets                  show items/abilities/moves
    python3 browse.py -i whimsicott --archetypes          group identical 6-mon cores
    python3 browse.py -i kingambit --export 1             Showdown paste of the top hit
    python3 browse.py -i heatran --source victoryroad     official + VR Circuit events only

Any Pokemon that is neither included nor excluded is free to appear or not
("may include"), which is the default for everything.
"""

import argparse
import difflib
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "data", "teams.json")


def load(path=DB):
    if not os.path.exists(path):
        sys.exit("No database at %s -- run: python3 scrape.py" % os.path.relpath(path, ROOT))
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def key(text):
    """Loose match key: 'Alolan Ninetales', 'ninetales-alola' -> 'ninetalesalola'."""
    return "".join(c for c in text.lower() if c.isalnum())


def resolve(db, names):
    """Turn user-typed names into slugs, dying with a suggestion if unknown."""
    index = {}
    for mon in db["pokemon"]:
        index.setdefault(key(mon["slug"]), mon["slug"])
        index.setdefault(key(mon["name"]), mon["slug"])
        # 'Alolan Ninetales' should also answer to 'ninetales'.
        index.setdefault(key(mon["slug"].split("-")[0]), mon["slug"])

    out = []
    for raw in names:
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            slug = index.get(key(part))
            if not slug:
                near = difflib.get_close_matches(key(part), index, n=3, cutoff=0.6)
                hint = " Did you mean: %s?" % ", ".join(index[n] for n in near) if near else ""
                sys.exit("Unknown Pokemon: %r.%s" % (part, hint))
            out.append(slug)
    return out


def filter_teams(db, include=(), exclude=(), any_of=(), min_players=0, min_strength=0.0, source=None):
    include, exclude, any_of = set(include), set(exclude), set(any_of)
    out = []
    for team in db["teams"]:
        mons = set(team["mons"])
        if not include <= mons:
            continue
        if mons & exclude:
            continue
        if any_of and not mons & any_of:
            continue
        tour = db["tournaments"][team["tournament"]]
        if tour["players"] < min_players or team["strength"] < min_strength:
            continue
        if source and (tour.get("basis") == "victoryroad") != (source == "victoryroad"):
            continue
        out.append(team)
    return out


def showdown(team):
    """A Showdown-style paste. Champions lists have no EVs, so none are printed."""
    if not team.get("sets"):
        return "(no moveset published for this team -- see %s)" % (team.get("list_url") or "?")
    lines = []
    for mon in team["sets"]:
        head = mon["name"] + (" @ %s" % mon["item"] if mon["item"] else "")
        lines.append(head)
        if mon.get("ability"):
            lines.append("Ability: %s" % mon["ability"])
        if mon.get("nature"):
            lines.append("%s Nature" % mon["nature"])
        lines += ["- %s" % mv for mv in mon["moves"]]
        lines.append("")
    return "\n".join(lines).strip()


def ordinal(n):
    if 10 <= n % 100 <= 20:
        return "%dth" % n
    return "%d%s" % (n, {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def show_team(db, team, sets=False):
    tour = db["tournaments"][team["tournament"]]
    names = {m["slug"]: m["name"] for m in db["pokemon"]}
    print("\n%s  %s  (%s, %d players, %s)"
          % (ordinal(team["place"]), team["player"], tour["name"], tour["players"], tour["date"]))
    print("  " + " / ".join(names.get(s, s) for s in team["mons"]))
    if team["record"]:
        print("  record %s   strength %.1f   %s" % (team["record"], team["strength"], tour["url"]))
    if sets:
        if team.get("sets"):
            for mon in team["sets"]:
                bits = [b for b in (mon["item"], mon["ability"], mon["nature"] and mon["nature"] + " Nature") if b]
                print("    %-18s %s" % (mon["name"], " | ".join(bits)))
                print("      %s" % ", ".join(mon["moves"]))
        elif team["list_url"]:
            print("    (moveset not downloaded: %s)" % team["list_url"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-i", "--include", action="append", default=[], metavar="MON",
                    help="team MUST have this Pokemon (repeatable, comma-separated)")
    ap.add_argument("-x", "--exclude", action="append", default=[], metavar="MON",
                    help="team must NOT have this Pokemon")
    ap.add_argument("-a", "--any", action="append", default=[], metavar="MON",
                    help="team must have at least one of these")
    ap.add_argument("--min-players", type=int, default=0, help="only events at least this big")
    ap.add_argument("--min-strength", type=float, default=0.0, help="only finishes this strong")
    ap.add_argument("--source", choices=["limitless", "victoryroad"],
                    help="only Limitless events, or only the official/VR events from Victory Road")
    ap.add_argument("-n", "--limit", type=int, default=15, help="teams to print (default: 15)")
    ap.add_argument("-s", "--sets", action="store_true", help="print items/abilities/moves")
    ap.add_argument("--archetypes", action="store_true",
                    help="group identical 6-Pokemon rosters instead of listing every entry")
    ap.add_argument("--export", type=int, metavar="N", help="print the Nth result as a Showdown paste")
    ap.add_argument("-l", "--list", action="store_true", help="list every Pokemon in the database")
    ap.add_argument("--db", default=DB)
    args = ap.parse_args()

    db = load(args.db)

    if args.list:
        total = len(db["teams"])
        print("%d Pokemon across %d teams (Regulation %s)\n" % (len(db["pokemon"]), total, db["regulation"]))
        for mon in db["pokemon"]:
            print("  %-22s %5d  %5.1f%%  (%s)"
                  % (mon["name"], mon["count"], 100.0 * mon["count"] / total, mon["slug"]))
        return

    include = resolve(db, args.include)
    exclude = resolve(db, args.exclude)
    any_of = resolve(db, args.any)
    teams = filter_teams(db, include, exclude, any_of, args.min_players, args.min_strength, args.source)

    bits = []
    if include:
        bits.append("with " + ", ".join(include))
    if exclude:
        bits.append("without " + ", ".join(exclude))
    if any_of:
        bits.append("any of " + ", ".join(any_of))
    print("%d teams %s(of %d in Reg %s)"
          % (len(teams), " ".join(bits) + " " if bits else "", len(db["teams"]), db["regulation"]))
    if not teams:
        return

    if args.export is not None:
        idx = args.export - 1
        if not 0 <= idx < len(teams):
            sys.exit("--export must be between 1 and %d" % len(teams))
        print()
        print(showdown(teams[idx]))
        return

    if args.archetypes:
        groups = {}
        for team in teams:
            k = tuple(sorted(team["mons"]))
            g = groups.setdefault(k, {"n": 0, "best": team})
            g["n"] += 1
            if team["strength"] > g["best"]["strength"]:
                g["best"] = team
        ranked = sorted(groups.values(), key=lambda g: (-g["n"], -g["best"]["strength"]))
        print("%d distinct rosters\n" % len(ranked))
        names = {m["slug"]: m["name"] for m in db["pokemon"]}
        for g in ranked[: args.limit]:
            print("%3dx  %s" % (g["n"], " / ".join(names.get(s, s) for s in sorted(g["best"]["mons"]))))
            show_team(db, g["best"], args.sets)
        return

    # Also useful: what else shows up alongside what you asked for.
    if include or exclude or any_of:
        partners = {}
        for team in teams:
            for slug in team["mons"]:
                if slug not in include:
                    partners[slug] = partners.get(slug, 0) + 1
        names = {m["slug"]: m["name"] for m in db["pokemon"]}
        top = sorted(partners.items(), key=lambda kv: -kv[1])[:8]
        if top:
            print("common partners: " + ", ".join(
                "%s %d%%" % (names.get(s, s), round(100 * c / len(teams))) for s, c in top))

    for team in teams[: args.limit]:
        show_team(db, team, args.sets)
    if len(teams) > args.limit:
        print("\n... %d more (use -n)" % (len(teams) - args.limit))


if __name__ == "__main__":
    main()
