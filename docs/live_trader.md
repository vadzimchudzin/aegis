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
- drawdown over 15% from peak equity: close everything and stay stopped until a person deletes
  the `halted` value in the state file;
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
