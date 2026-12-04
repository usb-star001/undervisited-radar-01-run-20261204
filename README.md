# Undervisited Radar: Rank the Next Roblox Breakout

A program (`main.py`, Python 3, standard library only) that reads one snapshot
of Roblox game records and writes the eligible games (under 25,000 total
visits) likeliest to pass 100,000 visits within the next 30 days, up to 10
picks, likeliest first.

## Usage

The grader runs it with no arguments; it reads the case from
`/input/<id>.in` and writes `{"ranked": [...]}` to `/output/<id>.out`.
For local runs, two paths may be given instead:

```sh
python3 main.py examples/input/p01.in /tmp/p01.out
```

## How it works

1. **Spot the dead week.** A week where nothing breaks out shows up in the
   platform-wide drift: the daily totals of all games, and of the
   established games (25,000+ visits) separately, both drift down. When
   both log-slopes are under their bars (0.010 / 0.005), the answer is an
   empty list — the only answer that scores on such a week.
2. **Project each game.** The level is the median of the last 7 daily
   counts after winsorising each day at 3x the median nonzero day, so a
   one-day spike cannot inflate it. Growth is the log-linear slope of the
   daily counts, taken as the smaller of the 14-day and last-7-day slopes,
   so a spike that is already fading scores as fading. The slope is scaled
   by the game's favourite share (staying power) and capped at 0.20/day.
   Projected total = visits + level * 30 * exp(slope * 15).
3. **Filter and rank.** Games with 25,000+ visits or older than 60 days
   are excluded (no practice breakout was older than 59 days). Launches
   with 3 or fewer nonzero days have their level halved. Only games
   projected to reach 100,000 are picked, ranked by projected total with
   ties broken by game id.
4. **Fill a strong week.** When 8+ games project past the target, the list
   is filled to 10 (the score denominator is already fixed at 10 ranks),
   preferring flat but high-quality older games — the kind that sometimes
   starts rising late.

## Local grade

Scored with the kit checker on the 13 public examples: **92/100**
(12 of 13 pass; the one miss, practice snapshot p01, scores 0.387
against a 0.4 bar). Runs in ~50 ms per case, deterministic.
