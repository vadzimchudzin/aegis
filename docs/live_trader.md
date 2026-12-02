# Autonomous trader (demo first)

`python -m aegis_lab.live` trades the five validated sleeves of `catalog_portfolio` by itself,
through MetaTrader 5. Nobody needs to press anything. Two agents run in one process:

**Trader.** Each minute it reads closed 1-minute bars and runs the sleeves (New York times):

| Sleeve | What it does | Size |
|---|---|---|
| asia | buy at 18:05, sell at 02:00, Tue-Fri sessions | 0.83 x equity notional |
| london_range | OCO stops on the 20:00-01:00 range (+0.02%), stop at the other side (max 0.6%), 2.5R target, break-even at 1.5R, exit 14:00 | 0.25% risk |
| london_30m | OCO on the 03:00-03:30 range, 2R target, entries until 12:00, exit 16:00 | 0.25% risk |
| ny_orb15 | OCO on the 09:30-09:45 range, 2R target, entries until 12:00, exit 16:00 | 0.27% risk |
| williams | OCO at the 18:05 open +/- 0.5 x previous session range, stop at the open, exit 16:30 | 0.32% risk |

When one OCO leg fills, the other is cancelled, and stop and target are reset from the real fill.

**Risk manager.** It has the last word:
- daily loss over 3%: close everything, no new trades until the next session;
- drawdown from peak equity: half size from 10%, quarter size from 15%; at 25% close everything
  and stay stopped until a person deletes the `halted` value in the state file;
- a session that ends before a sleeve's exit time (holiday early close, data outage): its orders
  are cancelled and its positions closed at the first bar of the next session;
- spread over $1.50: no new entries;
- at most 5 lots open and pending, at most 1% risk on one trade, a 2% disaster stop on Asia.

All limits are command-line flags. State (sleeve progress, pending orders, peak equity, halts) is
saved every minute to `~/aegis-live-state.json`, so a restart never doubles an order. Orders carry
magic numbers 26120201-05 and comment `aegis <sleeve>`; the trader never touches other orders.

## Check against the backtest

Replaying 2024 through the trader with zero costs reproduces the catalog_bt trades: every
backtest trade is matched, same side, R within 0.05 on 97-100% of trades. The trader also trades
the days when both OCO legs fill in one minute, which the backtest books as a full loss.

Replay of the untouched holdout (Mar 2025 - Nov 2026, $10,000, price-list costs, risk manager on):
+32.6%, no risk halts. London range +$1,535, Williams +$1,425, London 30m +$403, Asia +$249,
NY ORB -$113. At $10,000 some Williams trades are below 0.01 lot and are skipped; use $50,000+ on
the demo.

## Running it on the RoboForex demo

Needs Windows (the MetaTrader5 Python package is Windows only), a **hedging** MT5 account
(the sleeves overlap and can hold opposite positions) and server time = New York + 7 h.

```
pip install MetaTrader5 numpy
set AEGIS_MT5_PASSWORD=...
set AEGIS_REPORT_WEBHOOK=https://...   (optional: daily report at 17:05 NY)
python -m aegis_lab.live --broker mt5 --login 12345678 --server RoboForex-Demo --scale 1.0
```

Run it as a service (Task Scheduler "at startup", restart on failure). Replay any period:
`python -m aegis_lab.live --broker paper --replay bars.parquet --start 2026-01-01`.

## Stress tests

`python -m aegis_lab.live.stress --bars m1.parquet --start 2020-12-01 --equity 50000` replays the
real trader under worse conditions. Results Dec 2020 - Nov 2026, $50,000, costs scaled to the price
of the day (quoted at gold $4,150):

| Scenario | %/yr | Sharpe | max DD |
|---|---|---|---|
| RoboForex $0.12/oz round trip | +15.4 | 1.34 | 13.9% |
| cost $0.56 (Dukascopy median spread) | -0.3 | 0.00 | 17.7% |
| cost $0.80, slip $0.10 | -2.7 | -0.48 | 21.8% |
| rollover spread $3 + 2% of minutes at $5 | +5.3 | 0.62 | 14.6% |
| stop fills one minute late | +11.2 | 1.03 | 14.3% |
| 5% of bars missing | +16.7 | 1.43 | 13.5% |
| restart every 6 hours | +15.4 | 1.34 | 13.9% (identical: no doubled orders) |
| old rule: stop for good at 15% DD | +3.7 | 0.52 | stopped in Aug 2023 |
| size x2 / x3 | +17.7 / +18.0 | 1.05 / 0.94 | 18.0% / 23.0% |

Cost sweep without any risk stop: $0 +21.7%/yr, $0.12 +17.6, $0.25 +13.6, $0.40 +8.7,
$0.56 +3.7, $0.80 -1.8. Break-even is about $0.75/oz round trip: the edge lives only on a
low-cost account. A -8% one-minute gap with the Asia long open loses 6.3% of equity (the stop
cannot help in a gap); the risk manager then flattens. Monte Carlo of the trade order at $0.12:
median max DD 15%, 95th percentile 28%, chance of a loss over six years 0.1%.

The 1-minute history has holes (Mar 21-31, Apr 4-30, Jun 13-30 and Jul 11 - Sep 17 2025), so
2025 results cover about 8 of 12 months.
