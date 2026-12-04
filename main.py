#!/usr/bin/env python3
"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot (JSON: {"snapshot_date": ..., "games": [...]}) from the
input file and writes {"ranked": [...]} to the output file: the eligible
games (under 25,000 visits) most likely to reach 100,000 visits within the
30 days after the snapshot, likeliest first, at most 10.

Usage: main.py [input_path [output_path]]
  Defaults: the single /input/*.in file, writing /output/<id>.out.

Model (fitted on the 12 public practice snapshots, kept deliberately simple
and robust so it generalises to unseen simulated weeks):

* A game breaks out only if its daily visits keep growing. The core score
  is the log of a damped geometric projection of its next-30-days visits
  (from a spike-resistant recent level, growing at its log-slope, capped)
  divided by the visits it still needs to reach 100,000.
* Recent trend matters most: a game whose last 3 days run well above the
  previous 4 days is accelerating; one that is fading is penalised, and a
  one-day spike that then decays is penalised hard (spikes almost never
  break out, while steady growers do).
* Staying power shows, noisily, in favorites share and session length, so
  both enter as small bonuses (session length peaks around 18-22 minutes).
* New launches (all of their few nonzero days are recent) are scored on
  their own branch: level times a flat multiplier, with a rising within-launch
  slope and a long session as the good signs, and a very high launch level
  as a bad sign (big first burst that fades).
* Old games never break out in the practice data (0 of 868 aged 61+ days),
  and games under ~50 visits a day never do, so both are skipped.
* The week kind is inferred from platform-wide drift (established games'
  daily visits, last 3 days vs first 3): a no-breakout week drifts down, a
  quiet week is near flat, a normal week rises a little, a viral week rises
  a lot. That sets how many picks to emit: none when the week looks like a
  no-breakout week (an empty list scores 1 there and any pick scores 0),
  2 for a quiet week, 5 for a normal week, 10 for a viral week (where more
  than 10 games break out, so extra picks can only help).

Deterministic: no randomness, ties broken by game id. Stdlib only.
"""

import json
import math
import os
import sys

# --- tuned constants (from the 12 practice snapshots) -----------------------
AGE_MAX = 60          # games older than this never broke out in practice
LEVEL_MIN = 50        # mean visits/day over the last 3 days, below this never
SLOPE_CAP = 0.12      # cap on the daily log-growth rate used in the projection
LAUNCH_K = 100.0      # flat 30-day multiplier for a new launch's level
LAUNCH_LEVEL_HI = 1500.0  # launch levels above this are a fading burst
W_LVL_HI = 3.0        # weight of the high-launch-level penalty
W_LAUNCH_SLOPE = 1.0  # weight of a launch's within-history slope
W_SESS_LAUNCH = 1.2   # session-length weight for launches (their best signal)
W_FAV = 0.5           # favorites-share weight
W_SESS = 0.5          # session-length weight for established games
W_SLOPE = 1.5         # weight of the log-slope term for established games
W_RECENT = 0.7        # weight of the recent-trend term while accelerating
W_FADE = 1.0          # weight of the penalty while fading
W_SPIKE = 1.0         # weight of the penalty for an extreme recent jump
W_SPIKE_DECAY = 1.0   # weight of the penalty for a spike that then decays
W_YOUNG = 0.3         # small bonus for very young games

# Week-kind drift thresholds (established games' drift, then total drift).
NB_EST_DRIFT = 0.93   # below this, and total drift below NB_TOT_DRIFT: no-breakout
NB_TOT_DRIFT = 1.10
VIRAL_EST_DRIFT = 1.18  # at or above: viral week, emit 10
QUIET_TOT_DRIFT = 1.28  # below: quiet week (2 picks), else normal week (5 picks)


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    if n % 2:
        return float(vals[n // 2])
    return (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def log_slope(values):
    """Slope of log(v + 1) against time, ordinary least squares."""
    n = len(values)
    if n < 2:
        return 0.0
    ys = [math.log(v + 1) for v in values]
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in range(n))
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in enumerate(ys)) / den


def growth_factor(rate):
    """Sum of 30 days of geometric growth at daily log-rate `rate`."""
    if rate <= 1e-9:
        return 30.0
    return (math.exp(30.0 * rate) - 1.0) / (math.exp(rate) - 1.0)


def fav_term(fav_ratio):
    return W_FAV * (math.log(max(fav_ratio, 0.005)) - math.log(0.05))


def sess_term(session_min, weight):
    """Session length: rises to a peak around 18-22 minutes, then falls."""
    if session_min < 10:
        return weight * (session_min - 10.0) / 10.0
    if session_min <= 22:
        return weight * (session_min - 10.0) / 12.0
    return weight * (1.0 - (session_min - 22.0) / 25.0)


def score_game(game):
    """Score of one eligible game, or None if it cannot plausibly break out."""
    daily = game.get("daily_visits") or []
    visits = game.get("visits", 0)
    if visits >= 25000 or not daily:
        return None
    age = game.get("days_since_release", 1)
    if age > AGE_MAX:
        return None
    n = len(daily)
    last3 = sum(daily[-3:]) / 3.0
    if last3 < LEVEL_MIN:
        return None
    fav_ratio = game.get("favorites", 0) / max(1, visits)
    session = game.get("avg_session_min", 0.0)
    need = 100000 - visits

    nonzero_idx = [i for i, v in enumerate(daily) if v > 0]
    nonzero = len(nonzero_idx)

    # --- new launch: every nonzero day is recent ---------------------------
    if nonzero >= 1 and nonzero_idx[0] >= n - 6 and nonzero <= 6:
        level = sum(daily[i] for i in nonzero_idx) / nonzero
        slope = log_slope([daily[i] for i in nonzero_idx]) if nonzero >= 2 else 0.0
        score = math.log(level * LAUNCH_K / need)
        score += sess_term(session, W_SESS_LAUNCH)
        score += fav_term(fav_ratio)
        score += W_LAUNCH_SLOPE * min(max(slope, -0.3), 0.3)
        if level > LAUNCH_LEVEL_HI:
            score -= W_LVL_HI * math.log(level / LAUNCH_LEVEL_HI)
        return score

    # --- established game ---------------------------------------------------
    sustained = min(daily[-3:])
    if sustained <= 0:
        sustained = max(1.0, last3 * 0.3)
    prior = sum(daily[-7:-3]) / 4.0
    recent = last3 / max(1.0, prior)
    series = [daily[i] for i in nonzero_idx] if nonzero >= 3 else daily
    slope = log_slope(series)
    rate = min(max(slope, 0.0), SLOPE_CAP)
    score = math.log(sustained * growth_factor(rate) / need)

    # Recent trend: accelerating is good, fading is bad, an extreme jump
    # (usually a one-day spike) is bad.
    log_recent = math.log(max(recent, 0.05))
    if recent < 0.9:
        score += W_FADE * (log_recent - math.log(0.9))
    elif recent <= 2.5:
        score += W_RECENT * log_recent
    else:
        score += W_RECENT * math.log(2.5) - W_SPIKE * (log_recent - math.log(2.5))

    # One-day spike that then decays: the peak day towers over the days
    # before it, and the days after it fall back. Genuine fast growers keep
    # their level after the peak, so they are not penalised.
    peak = max(daily)
    peak_at = daily.index(peak)
    before = [daily[i] for i in range(peak_at) if daily[i] > 0]
    if len(before) >= 3:
        pre_level = median(before)
        if pre_level > 0 and peak > 5 * pre_level:
            if peak_at < n - 1:
                after = sum(daily[peak_at + 1:]) / (n - 1 - peak_at)
                decayed = after / peak < 0.6
            else:
                decayed = peak_at > 0 and daily[peak_at - 1] / peak < 0.3
            if decayed:
                score -= W_SPIKE_DECAY * math.log(peak / pre_level)

    score += fav_term(fav_ratio)
    score += sess_term(session, W_SESS)
    score += W_SLOPE * min(max(slope, 0.0), 0.35)
    if age <= 5:
        score += W_YOUNG * 0.5
    return score


def week_pick_count(games):
    """How many picks to emit, from platform-wide daily drift."""
    if not games:
        return 0
    n = len(games[0].get("daily_visits") or [])
    if n == 0:
        return 0

    def drift(subset):
        totals = [sum(g.get("daily_visits", [0] * n)[i] for g in subset)
                  for i in range(n)]
        return (sum(totals[-3:]) / 3.0) / max(1.0, sum(totals[:3]) / 3.0)

    total_drift = drift(games)
    established = [g for g in games if g.get("visits", 0) >= 25000]
    est_drift = drift(established) if established else total_drift

    if len(games) < 50:
        return 10  # too few games to judge the week kind; just rank
    if est_drift < NB_EST_DRIFT and total_drift < NB_TOT_DRIFT:
        return 0  # no-breakout week: an empty list is the only passing answer
    if est_drift >= VIRAL_EST_DRIFT:
        return 10
    if total_drift < QUIET_TOT_DRIFT:
        return 2
    return 5


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    scored = []
    for game in games:
        score = score_game(game)
        if score is not None:
            scored.append((score, str(game["id"])))
    scored.sort(key=lambda item: (-item[0], item[1]))
    count = week_pick_count(games)
    return [game_id for _, game_id in scored[:count]]


def find_input(path):
    if path:
        return path
    inputs = sorted(f for f in os.listdir("/input") if f.endswith(".in"))
    if not inputs:
        raise FileNotFoundError("no /input/*.in file found")
    return os.path.join("/input", inputs[0])


def main(argv):
    input_path = find_input(argv[1] if len(argv) > 1 else None)
    if len(argv) > 2:
        output_path = argv[2]
    else:
        base = os.path.splitext(os.path.basename(input_path))[0]
        output_path = os.path.join("/output", base + ".out")
    with open(input_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    ranked = rank_snapshot(snapshot)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
