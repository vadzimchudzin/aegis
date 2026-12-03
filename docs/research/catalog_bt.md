# Strategy catalog, batch 1: session effects and breakouts

Code: `python -m aegis_lab.research.catalog_bt` (all tables) and
`python -m aegis_lab.research.catalog_portfolio` (portfolio). Data: XAUUSD CFD 1-minute bars
2008-01 to 2025-02 (Hugging Face), New York time. Catalog numbers refer to the
[27-strategy catalog](https://pages.ando.so/sysai-2/27).

## How the test works

- 2008-2018 is in-sample: variants may be chosen there. 2019-2025 is out-of-sample and was only
  read after the portfolio rule below was fixed.
- Stop and limit orders fill at the level, or at the open if price gapped through it. A minute that
  touches both stop and target is a stop. No target in the entry minute. If both legs of an OCO
  pair fire in one minute the day counts as a full loss.
- Costs **A**: RoboForex Prime price list, $0.12/oz round trip, $0.03 slippage on stops.
  Costs **B**: Dukascopy median spread by time of day (Oct 2026: $0.56 most hours, $0.81 at
  18:05-18:30, $1.87 at 18:00), $0.05 slippage on stops. Swap -$0.60 long / +$0.19 short per
  night, triple on Wednesday. Dollar costs were measured with gold at $4150 and are scaled to the
  price of each day, so they stay a fixed share of price. The real RoboForex spread is not
  measured yet and decides which column is true.
- R = profit over the initial stop distance. %/yr assumes 0.5% risk per trade, no compounding.

## Results, net, 2008-2018 → 2019-2025

| # | Rule | A in → out | B in → out |
|---|---|---|---|
| 1 | Asia long 18:05 → 02:00, Mon-Thu | +3.1 bp (t 3.4) → +2.4 bp (t 2.5) | +1.8 bp (t 1.9) → +1.0 bp (t 1.0) |
| 1 | Asia long 18:30 → 02:00 | +2.6 bp (t 2.9) → +1.5 bp (t 1.5) | +1.6 bp → +0.4 bp |
| 4 | Pre-FOMC 02:00 → 13:55 | +12.9 bp (t 1.3) → +19.5 bp (t 2.5) | +11.8 bp → +18.4 bp |
| 5 | Follow the FOMC move to next day | +49.7 bp (t 2.3) → +9.8 bp (t 0.6) | +48.6 bp → +8.7 bp |
| 7 | London Asian-range breakout, MQL5 rules | +0.047R (t 1.6) → +0.057R (t 1.6) | +0.024R → +0.033R |
| 7 | same, no 0.3-1.6% range band | +0.060R (t 2.4) → +0.065R (t 2.0) | +0.030R → +0.036R |
| 8 | London 30-min ORB, 2R | +0.123R (t 4.1) → +0.033R (t 0.9) | +0.055R → −0.035R |
| 8 | same, stop ≥ 10% ADR | +0.119R (t 3.4) → +0.061R (t 1.5) | +0.064R → 0.000R |
| 9 | NY ORB 1 min | +0.054R → −0.062R | −0.196R → −0.253R |
| 9 | NY ORB 15 min | +0.072R (t 2.6) → +0.060R (t 1.8) | +0.014R → +0.008R |
| 9 | NY ORB 30 min | +0.047R (t 1.9) → +0.062R (t 2.1) | +0.005R → +0.024R |
| 9 | NY ORB 60 / 180 min | ≈ 0 | ≈ 0 |
| 10 | Donchian M15 N=20 (± ATR filter) | −0.012R → −0.016R | −0.049R → −0.056R |
| 10 | Donchian M15 N=55 | +0.051R (t 1.5) → +0.035R (t 0.9) | +0.020R → 0.000R |
| 11 | Daily 20/10 breakout, SMA200 regime | +0.09R (n 63, t 0.5) → +0.16R (n 35, t 0.5) | same |
| 13 | Williams k=0.5 | +0.128R (t 3.5) → +0.035R (t 0.9) | +0.106R → +0.012R |
| 13 | Williams k=0.7 | +0.096R (t 2.9) → +0.045R (t 1.3) | +0.079R → +0.028R |

Gross (zero-cost) R of the breakouts is +0.04 to +0.15; the same simulator gives ≈ 0 gross for
Donchian N=20 and NY ORB 1 min out of sample, so it does not invent edge.

## Portfolio (sleeves chosen on 2008-2018 only)

Rule: best variant per strategy with t ≥ 2 on 2008-2018 at costs A, each scaled to 5% volatility on
2008-2018. That picks Asia 18:05, London range (no band), London 30 min, NY ORB 15, Williams 0.5.
Correlations out of sample are ≤ 0.4 (London range vs Williams), mostly ≈ 0.

| Costs | 2008-2018 | 2019-2025 |
|---|---|---|
| A | +23.5%/yr, Sharpe 1.92, max DD 12%, 11/11 years up | +15.1%/yr, Sharpe 1.19, max DD 17%, 7/7 years up |
| B | +12.2%/yr, Sharpe 1.00, max DD 18%, 9/11 years up | +3.0%/yr, Sharpe 0.24, max DD 26%, 4/7 years up |

Sizes: Asia 0.83× notional; breakouts 0.25-0.32% risk per trade.

## What it means

- Every edge here is about 0.05-0.1R or 2-3 bp a trade. The spread decides whether it is money.
  At the price list (A) the portfolio holds out of sample; at Dukascopy spreads (B) it is close to
  flat.
- Out of sample the 2008-2018 favourites shrink (London 30 min, Williams); the steady ones are
  Asia 18:05, London range breakout and NY ORB 15-30 min.
- Pre-FOMC is stronger out of sample (t 2.5) but did not pass the in-sample rule; keep it as a
  small add-on. The FOMC follow trade was a 2008-14 effect.
- Donchian M15 and the daily trend breakout show no edge on this data. The +37.8R external
  result for Donchian M15 is not reproduced.

## Next

1. Log the real RoboForex spread at 18:05, 18:30, 01:00, 03:30, 09:45, 10:00, 14:00 on the demo.
2. Re-run with that spread. Go live only with sleeves still positive at the measured cost.
3. Data after 2025-02 (Dukascopy) as a final untouched check.
