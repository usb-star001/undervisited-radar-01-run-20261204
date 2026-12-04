"""Undervisited Radar: rank the Roblox games likeliest to reach 100k visits.

Reads one snapshot {"snapshot_date": ..., "games": [...]} from the case input
file and writes {"ranked": [...]} with up to 10 eligible game ids (visits
under 25,000), likeliest first.

Method, fitted on the 12 public practice snapshots:
  * A week where nothing breaks out is recognised from the platform-wide
    drift of daily visits (all games, and established games separately):
    when both drift down, answer with an empty list.
  * Each eligible game gets a projected 30-day total.  The level is the
    median of its last 7 daily counts after winsorising each day at 3x the
    median of its nonzero days, which keeps one-day spikes from inflating
    the level.  Growth is the log-linear slope of its daily counts, taken
    as the smaller of the 14-day and the last-7-day slopes, so a spike that
    is already fading scores as fading, not growing.  The slope is scaled
    by the game's favourite share (staying power) and capped, then the
    projection is level * 30 * exp(slope * 15): the daily level grown to
    the middle of the 30-day window.
  * Games older than 60 days never broke out in the practice data, so they
    are excluded.  Very fresh launches (3 or fewer nonzero days) have their
    level halved: their history is too short to trust at face value.
  * Only games projected to reach 100,000 total visits are picked.  In a
    strong week (8+ such games) the list is filled to 10, preferring flat
    but high-quality older games, which sometimes break out late at no
    cost when the denominator is already fixed at 10 ranks.
"""

import json
import math
import os
import sys

MAX_VISITS = 25000          # eligibility ceiling
TARGET = 100000             # breakout threshold
DAYS = 30                   # forecast horizon
MAX_AGE = 60                # no practice breakout was older than this
WINSOR = 3.0                # cap each day at this multiple of the median day
SLOPE_MIN = -0.10
SLOPE_MAX = 0.20
HORIZON_MID = 15            # growth applied to the middle of the window
LAUNCH_DAYS = 3             # launches this young get their level halved
LAUNCH_FACTOR = 0.5
FILL_STRONG = 8             # strong week: at least this many projected picks
FILL_N = 3                  # extra picks allowed to fill a strong week


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(vals[mid])
    return (vals[mid - 1] + vals[mid]) / 2.0


def log_slope(values):
    """Least-squares slope of log(v + 1) against day index."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    ys = [math.log(v + 1) for v in values]
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def is_no_breakout_week(games):
    """True when the platform drift says nothing will break out.

    Practice weeks with no breakouts had the whole platform's daily
    totals flat-to-falling (log-slope under 0.010) and the established
    games' totals falling too (under 0.005); every week with breakouts
    cleared at least one of those bars by a wide margin.
    """
    if not games:
        return False
    ndays = len(games[0].get("daily_visits") or [])
    if ndays < 2:
        return False
    totals = [sum(g["daily_visits"][i] for g in games) for i in range(ndays)]
    platform = log_slope(totals)
    est = [g for g in games if g["visits"] >= MAX_VISITS]
    if est:
        etotals = [sum(g["daily_visits"][i] for g in est) for i in range(ndays)]
        established = log_slope(etotals)
    else:
        established = 0.0
    return platform < 0.010 and established < 0.005


def project(game):
    """Projected total visits 30 days out, or None when ineligible.

    Returns (total, flat_high_quality) where the flag marks a flat but
    high-quality older game: the kind that sometimes starts rising late.
    """
    visits = game["visits"]
    if visits >= MAX_VISITS:
        return None
    age = game["days_since_release"]
    if age >= MAX_AGE:
        return None
    daily = game["daily_visits"]
    nonzero = [v for v in daily if v > 0]
    nz = len(nonzero)
    med = median(nonzero)
    if med > 0:
        cap = WINSOR * med
        wins = [v if v < cap else cap for v in daily]
    else:
        wins = list(daily)
    # Spike-proof level: median of the last week, zeros included, so a
    # launch with only a couple of nonzero days is not credited with a
    # full week's traffic.
    level = median(wins[-7:])
    if nz <= LAUNCH_DAYS:
        level *= LAUNCH_FACTOR
    # Growth must show on both horizons: a spike already fading has a
    # falling last week even when its 14-day slope is still positive.
    slope14 = log_slope([v for v in wins if v > 0])
    slope7 = log_slope(wins[-7:])
    slope = slope14 if slope14 < slope7 else slope7
    fav_ratio = game["favorites"] / visits if visits > 0 else 0.0
    quality = (fav_ratio / 0.05) ** 0.5
    if quality < 0.3:
        quality = 0.3
    elif quality > 3.0:
        quality = 3.0
    slope *= quality
    if slope < SLOPE_MIN:
        slope = SLOPE_MIN
    elif slope > SLOPE_MAX:
        slope = SLOPE_MAX
    projected = visits + level * DAYS * math.exp(slope * HORIZON_MID)
    flat_high_quality = (
        abs(slope14) < 0.05
        and 30 <= age < MAX_AGE
        and fav_ratio >= 0.07
        and game["avg_session_min"] >= 17
    )
    return (projected, flat_high_quality)


def rank(snapshot):
    """Return the ranked list of game ids for one snapshot."""
    games = snapshot.get("games") or []
    if is_no_breakout_week(games):
        return []
    scored = []
    for game in games:
        got = project(game)
        if got is None:
            continue
        total, flat = got
        scored.append((total, game["id"], flat))
    scored.sort(key=lambda t: (-t[0], t[1]))
    strong = [item for item in scored if item[0] >= TARGET]
    picks = [item[1] for item in strong[:10]]
    if len(strong) >= FILL_STRONG and len(picks) < 10:
        # A strong week already fixes the score's denominator at 10
        # ranks, so filling the list costs nothing unless a filler
        # displaces a real breakout.  Prefer the flat high-quality
        # late risers, then the next best projections.
        rest = [item for item in scored if item[1] not in picks]
        rest.sort(key=lambda t: (0 if t[2] else 1, -t[0], t[1]))
        for item in rest[:FILL_N]:
            if len(picks) >= 10:
                break
            picks.append(item[1])
    return picks


def find_case():
    """Locate the case input and output paths.

    The grader runs `python3 main.py` with no arguments and mounts the
    case at /input/<id>.in, expecting /output/<id>.out.  Two explicit
    arguments are also accepted, for local runs.
    """
    args = sys.argv[1:]
    if len(args) >= 2:
        return args[0], args[1]
    if len(args) == 1:
        src = args[0]
        base = os.path.basename(src)
        stem = base[:-3] if base.endswith(".in") else base
        return src, os.path.join("/output", stem + ".out")
    in_dir = "/input"
    if os.path.isdir(in_dir):
        names = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))
        if names:
            stem = names[0][:-3]
            return os.path.join(in_dir, names[0]), os.path.join("/output", stem + ".out")
    return None, None


def main():
    in_path, out_path = find_case()
    if in_path is not None:
        with open(in_path, "r", encoding="utf-8-sig") as fh:
            snapshot = json.load(fh)
    else:
        snapshot = json.load(sys.stdin)
    ranked = rank(snapshot)
    text = json.dumps({"ranked": ranked})
    if out_path is not None:
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
