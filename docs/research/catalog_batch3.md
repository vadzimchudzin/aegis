# Strategy catalog, batch 3: night vs day, LBMA fixing, daily structure breakout

Code: `python -m aegis_lab.research.catalog_batch3`. Same data, fills, costs (G gross, A RoboForex
price list, B Dukascopy spread by hour) and split (2008-2018 / 2019-2025) as
[catalog_bt.md](catalog_bt.md).

## Results (costs A, net; G and B in the script output)

| # | Rule | 2008-2018 | 2019-2025 | Verdict |
|---|---|---|---|---|
| 2 | Long 18:05 → 08:20 | −0.1 bp (t −0.1) | +2.7 bp (t 1.9) | Worse than Asia alone |
| 2 | Long 02:00 → 08:20 (night after Asia) | −3.1 bp (t −2.7) | +0.7 bp | No edge: the night effect is the 18:00-02:00 window |
| 2 | Short 08:20 → 13:30 | +1.5 bp (t 1.0) | +0.1 bp | No edge |
| 6 | PM fix (15:00 London): 30-min pre-move, first minute, fade | −0.4…−0.1 bp | −0.4…+0.0 bp | Dead, before and after 2015 |
| 6 | AM fix (10:30 London) | −0.7…+0.1 bp | −0.6…+0.1 bp | Dead |
| 11 | D1 20-day breakout, SMA200 regime, swing-10 trailing stop, 50% giveback rule | +0.04R (t 0.3, n 72) | +0.29R (t 1.2, n 40) | Too few trades to tell; out-of-sample gain is mostly gold's 2019-25 rally |
| 11 | same, 55-day | +0.08R (n 49) | +0.23R (n 30) | same |

London fixing times are converted to New York per day (DST weeks differ).

## What it means

- Nothing new survives. The Asia drift (18:05-02:00) stays the only night effect; extending it
  to 08:20 or trading the day session adds nothing.
- The LBMA fixing anomaly from Caminschi & Heaney (2007-12) is not visible in 1-minute CFD data
  in any period; at Dukascopy spreads every variant loses.
- The trailing-stop daily breakout is positive in every variant, but with 4-6 trades a year it
  cannot be confirmed (t < 1.5). Keep it as a candidate trend sleeve for a later multi-asset
  check, not for live trading now.

Small fix in catalog_bt: Williams exit cost was passed 1630 instead of 16:30 as minutes (990).
Both fall in the base spread bucket, so no number changes.
