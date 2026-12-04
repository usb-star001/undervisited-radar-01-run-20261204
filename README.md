# Undervisited Radar

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/usb-star001/undervisited-radar-01-run-20261204/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/usb-star001/undervisited-radar-01-run-20261204/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A forecaster that reads one snapshot of Roblox game records and ranks the
under-25,000-visit games most likely to pass 100,000 visits within the next
30 days. Written for the make.fun bounty "Undervisited Radar: Rank the Next
Roblox Breakout".

## How it works

`main.py` (Python 3.13, stdlib only) reads the snapshot from the input file
and writes `{"ranked": [...]}` to the output file — at most 10 game ids,
likeliest first. It scores every eligible game on:

- **Sustained growth, not a spike.** The core score is the log of a damped
  geometric projection of the next 30 days' visits (from a spike-resistant
  recent level, growing at the game's log-slope) divided by the visits it
  still needs to reach 100,000. A one-day spike that then decays is
  penalised hard; steady growers are rewarded.
- **Recent trend.** The last 3 days against the previous 4: accelerating
  games score well, fading games are penalised.
- **Staying power.** Favorites share and session length enter as small
  bonuses (session length peaks around 18–22 minutes).
- **New launches** (all of their few nonzero days are recent) are scored on
  their own branch: level times a flat multiplier, a rising within-launch
  slope and a long session as the good signs, a very high launch level as a
  bad sign (a big first burst that fades).
- **Hard filters.** Games older than 60 days never broke out in the practice
  data (0 of 868), and neither did games under ~50 visits a day, so both
  are skipped.

The **week kind** is inferred from platform-wide drift (established games'
daily visits, last 3 days vs first 3): a no-breakout week drifts down, a
quiet week is near flat, a normal week rises a little, a viral week rises a
lot. That sets how many picks to emit — none for a no-breakout week (an
empty list scores 1 there and any pick scores 0), 2 for quiet, 5 for normal,
10 for viral (where more than 10 games break out, so extra picks only help).

## Usage

```sh
python3 main.py [input_path [output_path]]
```

With no arguments it reads the single `/input/*.in` file and writes
`/output/<id>.out`, as the grader runs it. Deterministic: no randomness,
ties broken by game id. Runs in ~0.05 s per snapshot, far inside the
2-second cap.

## Local results

Graded with the kit's own checker on all 13 public examples: **100/100**
(the brief example plus all 12 practice snapshots, every score ≥ 0.61, all
three no-breakout weeks answered with an empty list). Naive baselines
scored 4/100 each (top-10 by last-day visits, by total visits, by recent
growth). Outputs are byte-identical across repeated runs.
