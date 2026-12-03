"""Stress tests of the live trader on history: costs, spread spikes, slow fills, missing data,
restarts, a synthetic crash, bigger size, and a Monte Carlo of the trade sequence.

    python -m aegis_lab.live.stress --bars m1.parquet [--start 2020-12-01] [--equity 50000]

Each scenario replays the bars through the real Trader and RiskManager with a PaperBroker that
is made worse in one way. Prints one row per scenario.
"""

from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import random
import tempfile
from multiprocessing import Pool

import numpy as np

from .broker import OZ_PER_LOT, PaperBroker
from .engine import RiskLimits, RiskManager, RiskState, Trader
from .sleeves import Bar, portfolio


class StressBroker(PaperBroker):
    """PaperBroker with a spread that depends on time and luck, cost tied to that spread, and
    optional one-minute delay on stop fills (the order is seen late and fills at the next open)."""

    REF = 4150.0  # dollar costs are given at this gold price and scaled to the price of the day

    def __init__(self, equity, comm=0.0, slip=0.03, base_spread=0.3, spikes=None, late=False, seed=1,
                 scaled=True):
        super().__init__(equity, cost_rt=0.0, slip=slip, spread=base_spread)
        self.scaled = scaled
        self.slip0 = slip
        self.comm, self.base, self.spikes, self.late = comm, base_spread, spikes or {}, late
        self.rng = random.Random(seed)
        self._cur_spread = base_spread
        self._entry_spread = {}
        self._late = []

    def _spread_at(self, t):
        s = self.base
        hm = t.hour * 100 + t.minute
        if 1700 <= hm < 1805:
            s = max(s, self.spikes.get("rollover", s))
        if self.spikes.get("p") and self.rng.random() < self.spikes["p"]:
            s = self.spikes["size"]
        return s

    def spread(self):
        return self._cur_spread

    def _k(self):
        return self._px / self.REF if self.scaled and self._px else 1.0

    def feed(self, bar):
        self._cur_spread = self._spread_at(bar.t) * (bar.o / self.REF if self.scaled else 1.0)
        self.slip = self.slip0 * (bar.o / self.REF if self.scaled else 1.0)
        half = self._cur_spread / 2
        if self.late:
            for o in self._late:  # fill orders seen one bar late at this open, or worse
                fill = max(o.level, bar.o) if o.side == 1 else min(o.level, bar.o)
                self._orders[o.id] = o
                o.level = fill
            self._late = []
            for oid, o in list(self._orders.items()):
                hit = bar.h >= o.level if o.side == 1 else bar.l <= o.level
                if hit and not getattr(o, "_due", False):
                    o._due = True
                    self._late.append(self._orders.pop(oid))
        before = set(self._pos)
        super().feed(bar)
        for pid in set(self._pos) - before:
            p = self._pos[pid]
            p.entry += p.side * half
            self._entry_spread[pid] = half

    def market(self, sleeve, side, lots, sl):
        pid = super().market(sleeve, side, lots, sl)
        self._pos[pid].entry += side * self._cur_spread / 2
        return pid

    def _exit(self, pid, px, why):
        p = self._pos[pid]
        px -= p.side * self._cur_spread / 2
        super()._exit(pid, px, why)
        c = self.comm * self._k() * p.lots * OZ_PER_LOT
        self.cash -= c
        self.closed[-1]["pnl"] -= c


def load(path, start):
    import pandas as pd

    df = pd.read_parquet(path).loc[start:]
    return [Bar(t.to_pydatetime(), o, h, l, c) for t, o, h, l, c in
            zip(df.index, df.o.to_numpy(), df.h.to_numpy(), df.l.to_numpy(), df.c.to_numpy())]


def run(name, bars, equity, broker, limits=None, scale=1.0, restart_every=0, crash=None, drop=0.0):
    lim = limits or RiskLimits()
    tmp = pathlib.Path(tempfile.mkdtemp()) / "state.json"
    ev = []

    def mk():
        return Trader(broker, portfolio(scale), RiskManager(lim, RiskState()),
                      tmp if restart_every else None, log=ev.append)

    tr = mk()
    rng = random.Random(7)
    peak, mdd, curve = equity, 0.0, []
    day = None
    for i, b in enumerate(bars):
        if drop and rng.random() < drop:
            continue
        if crash and b.t >= crash[0] and not crash[2]:
            k = 1 + crash[1]
            b = Bar(b.t, b.o * k, b.h * k, b.l * k, b.c * k)
            crash[2] = True
            shift = k
        elif crash and crash[2]:
            b = Bar(b.t, b.o * shift, b.h * shift, b.l * shift, b.c * shift)
        if restart_every and i % restart_every == 0 and i:
            tr = mk()
        broker.set_price(b.o)
        tr.step(b.t, broker.bars(3000))
        broker.feed(b)
        if b.t.date() != day:
            day = b.t.date()
            e = broker.equity()
            curve.append(e)
            peak = max(peak, e)
            mdd = max(mdd, 1 - e / peak)
    pnl = [c["pnl"] for c in broker.closed]
    eq = np.array(curve)
    r = np.diff(eq) / eq[:-1]
    yrs = (bars[-1].t - bars[0].t).days / 365.25
    return {"name": name, "end": broker.equity(), "cagr": (broker.equity() / equity) ** (1 / yrs) - 1,
            "sharpe": r.mean() / r.std() * np.sqrt(365) if r.std() else 0, "mdd": mdd,
            "trades": len(pnl), "halts": [e for e in ev if "RISK" in e],
            "skips": sum("skip entry" in e for e in ev), "pnl": pnl,
            "dup": _duplicates(broker.closed)}


def _duplicates(closed):
    """Two trades of one sleeve opened in one session means a doubled order."""
    seen, dup = set(), 0
    for c in closed:
        k = (c["sleeve"], (c["opened"] + dt.timedelta(hours=7)).date(), c["side"])
        dup += k in seen
        seen.add(k)
    return dup


def scenario(args):
    name, path, start, equity = args
    bars = load(path, start)
    B = lambda **k: StressBroker(equity, **k)
    S = {
        "base: RoboForex $0.12 round trip": lambda: run(name, bars, equity, B(base_spread=0.12)),
        "cost $0.56 (Dukascopy median spread)": lambda: run(name, bars, equity, B(base_spread=0.56, slip=0.05)),
        "cost $0.80, slip $0.10": lambda: run(name, bars, equity, B(base_spread=0.80, slip=0.10)),
        "rollover spread $3 + 2% of minutes $5": lambda: run(
            name, bars, equity, B(base_spread=0.12, spikes={"rollover": 3.0, "p": 0.02, "size": 5.0})),
        "stop fills one minute late": lambda: run(name, bars, equity, B(base_spread=0.12, late=True)),
        "late fills + cost $0.56": lambda: run(name, bars, equity, B(base_spread=0.56, slip=0.05, late=True)),
        "5% of bars missing": lambda: run(name, bars, equity, B(base_spread=0.12), drop=0.05),
        "restart every 6 hours": lambda: run(name, bars, equity, B(base_spread=0.12), restart_every=360),
        "crash -8% in one minute, Asia long open": lambda: run(
            name, bars, equity, B(base_spread=0.12), crash=[dt.datetime(2025, 4, 22, 20, 0), -0.08, False]),
        "old rule: stop for good at 15% drawdown": lambda: run(
            name, bars, equity, B(base_spread=0.12), limits=RiskLimits(max_dd_pct=15.0, dd_ladder=())),
        "size x2": lambda: run(name, bars, equity, B(base_spread=0.12), scale=2.0),
        "size x3": lambda: run(name, bars, equity, B(base_spread=0.12), scale=3.0),
    }
    return S[name]()




def monte_carlo(pnl, equity, n=10_000, seed=3):
    rng = np.random.default_rng(seed)
    p = np.array(pnl)
    paths = rng.choice(p, size=(n, len(p)), replace=True).cumsum(axis=1) + equity
    peak = np.maximum.accumulate(paths, axis=1)
    dd = (1 - paths / peak).max(axis=1)
    return {"dd50": np.median(dd), "dd95": np.quantile(dd, 0.95), "dd99": np.quantile(dd, 0.99),
            "p_loss": (paths[:, -1] < equity).mean(), "p_dd15": (dd > 0.15).mean()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", required=True)
    ap.add_argument("--start", default="2020-12-01")
    ap.add_argument("--equity", type=float, default=50_000)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    names = ["base: RoboForex $0.12 round trip", "cost $0.56 (Dukascopy median spread)",
             "cost $0.80, slip $0.10", "rollover spread $3 + 2% of minutes $5", "stop fills one minute late",
             "late fills + cost $0.56", "5% of bars missing", "restart every 6 hours",
             "crash -8% in one minute, Asia long open", "old rule: stop for good at 15% drawdown",
             "size x2", "size x3"]
    with Pool(a.jobs) as pool:
        res = pool.map(scenario, [(n, a.bars, a.start, a.equity) for n in names])
    print("| Scenario | end equity | %/yr | Sharpe | max DD | trades | skipped | risk halts | doubled |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in res:
        print(f"| {r['name']} | {r['end']:,.0f} | {r['cagr'] * 100:+.1f} | {r['sharpe']:.2f} | "
              f"{r['mdd'] * 100:.1f}% | {r['trades']} | {r['skips']} | {len(r['halts'])} | {r['dup']} |")
    for r in res:
        for h in r["halts"][:3]:
            print(f"  {r['name']}: {h}")
    for r in res[:3]:
        mc = monte_carlo(r["pnl"], a.equity)
        print(f"MC {r['name']}: DD median {mc['dd50']:.1%}, 95% {mc['dd95']:.1%}, 99% {mc['dd99']:.1%}, "
              f"P(DD>15%) {mc['p_dd15']:.1%}, P(loss over period) {mc['p_loss']:.1%}")


if __name__ == "__main__":
    main()
