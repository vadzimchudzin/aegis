# Strategy catalog, batch 4: popular retail setups (#21, #23-#27)

Code: `python -m aegis_lab.research.catalog_batch4`. Same data, fills, costs and split as
[catalog_bt.md](catalog_bt.md). Intraday setups need a stop of at least 10% of the 14-day range.
#22 (VWAP / value area) is not tested: the CFD minute data has no real volume.

| # | Rule | Costs A, 2008-2018 | Costs A, 2019-2025 | Verdict |
|---|---|---|---|---|
| 21 | RSI(2) < 10 above SMA200, D1, exit on close > SMA5 | +21 bp/trade (t 0.9, n 60) | +14 bp (t 0.5, n 41) | ~1%/yr, mostly gold's rise; no edge |
| 23 | ICT Silver Bullet: first M5 FVG 10:00-11:00, limit at mid, 2R | +0.11R (t 1.4, n 334) | +0.01R (t 0.1, n 310) | Decayed to zero; negative at costs B |
| 24 | Fade a sweep of the Asia range 02:00-11:00, 2R | −0.11R | −0.20R | Loses, worse at costs B |
| 25 | Turtle Soup D1, 2R or 3 days | +0.18R (t 1.1, n 62) | +0.10R (t 0.5, n 40) | Too few trades, not significant |
| 26 | Bollinger(20,2) H1 fade to middle band | −2.1 bp | −2.4 bp | Loses in every period |
| 27 | Buy after a 0.5% one-hour drop once the next hour is green, hold 4h | +0.1 bp | −3.1 bp | No edge |

The catalog's C ratings hold. No retail setup beats costs out of sample. Silver Bullet and Turtle
Soup are positive before 2019 but fade; keep them only as candidate features in a trade-selection
model, never as stand-alone systems.
