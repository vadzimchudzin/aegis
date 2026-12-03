# Walk-forward check to November 2026

Code: `python -m aegis_lab.research.walk_forward`. Output: costs A (RoboForex price list) and B
(Dukascopy spread by hour), swap included.

## New data

1-minute bars now run to 11 Nov 2026: the cached file to Feb 2025, the Hugging Face file to
30 Sep 2025, HistData M1 (huggingface.co/datasets/vichetkao/xauusd_dataset_2026) to 9 Jan 2026,
then Dukascopy BID ticks (github.com/Touhid-HZ/xauusd-tick-data-2026) resampled to 1 minute.
Seams and the 17:00-18:00 New York break were checked in every source.

## 1. Untouched holdout, March 2025 - November 2026

The six-sleeve portfolio chosen on 2008-2018 (catalog_portfolio), unchanged:

| Costs | Return | Sharpe | Vol | Max DD | Months up |
|---|---|---|---|---|---|
| A | +44.3% (20 months) | 1.86 | 13.6% | 10.5% | 67% |
| B | +31.6% | 1.32 | 13.6% | 12.1% | 62% |

By sleeve (costs A): Williams 0.5 +15.0% (t 2.4), London range +13.3% (t 2.2), London 30m +9.1%,
Asia 18:05 +6.3%, NY ORB 15 +0.6%. 2025-26 was a very volatile, rising gold market, which helps
breakouts; one strong period is not proof.

## 2. Last 3 years vs all history for choosing sleeves

Each test year picks, per family, the best variant with train t >= 1.5 and sizes it on the same
window.

| Window | 2015-2026 %/yr | Sharpe | 2020-2026 %/yr | Sharpe |
|---|---|---|---|---|
| Costs A, last 3 years | +9.9 | 1.01 | +5.1 | 0.58 |
| Costs A, all history | +18.6 | 1.44 | +18.0 | 1.38 |
| Costs B, last 3 years | +0.8 | 0.12 | +0.8 | 0.12 |
| Costs B, all history | +3.5 | 0.39 | +5.6 | 0.57 |

Choosing on the recent 3 years is worse in every period, including after 2020: with ~250 trades
per sleeve, a 3-year t-stat is mostly noise, so the pick chases last year's luck. Long history
picks the same stable set every year. Keep the fixed portfolio and long-window selection.
