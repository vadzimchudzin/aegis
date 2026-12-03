# Strategy catalog, batch 2: macro and flow filters

Code: `python -m aegis_lab.research.catalog_filters`. Builds on batch 1
([catalog_bt.md](catalog_bt.md)): same data, fills and cost models A (RoboForex price list) and
B (Dukascopy spread by time of day), same split (choose on 2008-2018, check on 2019-2025).

## Question

Batch 1 left six sleeves with an edge: Asia 18:05, pre-FOMC, London range breakout, London
30-min ORB, NY ORB 15 min, Williams k=0.5. The catalog said filters #12-#20 are not systems of
their own but may decide *when* to trade them. Does any filter raise the Sharpe ratio both in and
out of sample?

## Filters, fixed in advance from the catalog

| # | Rule | Data and lag |
|---|---|---|
| 12 | Trade only in the direction of gold's 12-month return | own closes, previous day |
| 14a | Block longs when 10y real yield and broad dollar both rose over 20 days; block shorts when both fell | FRED DFII10, DTWEXBGS, +2 business days |
| 14b | Size 1 with the macro signal, 0.5 when mixed, 0 against | same |
| 15 | Managed money net long / OI above the 3-year 90th percentile: no new longs; below 10th: no new shorts | CFTC disaggregated COT, code 088691, usable from the Monday after the Tuesday report |
| 17 | Half size in May-July | calendar |
| 20 | No trades on NFP day (first Friday) | calendar; BLS moves the date a few times a decade |

Not testable here: #16 dealer gamma (paid data), #18 Shanghai premium (no free history),
#19 gold/silver ratio (no silver minute data loaded).

## Results: Sharpe 2008-2018 / 2019-2025

Portfolio = six sleeves, each scaled to 5% volatility on unfiltered 2008-2018 returns.

| Filter | Costs A portfolio | Costs B portfolio | Trades kept |
|---|---|---|---|
| none | 1.94 / 1.38 (+17.9%/yr OOS) | 1.07 / 0.43 (+5.7%/yr) | 100% |
| #12 trend 12m | 1.44 / 1.22 | 0.87 / 0.57 | 56% |
| #14a rates+USD block | 1.72 / 1.11 | 1.00 / 0.37 | 70% |
| #14b rates+USD size | 1.55 / 0.86 | 0.91 / 0.16 | 51% |
| #15 COT extreme | 1.60 / 0.99 | 0.82 / 0.12 | 83% |
| #17 half size May-Jul | 1.99 / 1.36 | 1.15 / 0.46 | 87% |
| #20 skip NFP day | 1.93 / 1.39 | 1.08 / 0.47 | 96% |

Per sleeve (costs A), the only clear in-and-out gains: #14a on London range and London 30 min,
#12 on pre-FOMC, #15 on NY ORB 15. Each is one cell among 36; with this many tries such cells are
expected by chance.

## What it means

- No macro or flow filter improves the portfolio. Real rates + dollar, COT and the 12-month trend
  all cut it by 0.2-0.5 Sharpe out of sample. They remove the Asia and breakout trades that make
  the money: these edges do not depend on the macro regime.
- The calendar rules (#17, #20) are neutral (±0.05). Keep #20 as a risk rule, because the NFP
  minute has the widest spread of the day, not because it adds return.
- The 2022+ break of the real-rate link (catalog #14) shows here too: the filter worked in
  2008-2018 for the London sleeves and stopped after.
- Use the macro data as features in a trade-selection model later, not as hard on/off switches.

## Next

Batch 3: the remaining time and breakout rules not yet coded (#2 night vs day, #6 LBMA fixing
2015+, #11 with the Rogue Quant exits, #22 VWAP on GC futures data) and the setups #21-#27 as
model features only.
