"""Catalog batch 3: night vs day (#2), LBMA fixing (#6), daily structure breakout with trailing
exits (#11, Rogue Quant style). Same data, costs and split as catalog_bt.

    python -m aegis_lab.research.catalog_batch3 [--data DIR]
"""

from __future__ import annotations

import argparse
import pathlib
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import catalog_bt as cb
from .gold_sessions import minutes

LON, NY = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")


def london_in_ny(day: pd.Timestamp, hh: int, mm: int) -> int:
    """New York hhmm of London time hh:mm on that calendar day (DST weeks differ)."""
    t = datetime(day.year, day.month, day.day, hh, mm, tzinfo=LON).astimezone(NY)
    return t.hour * 100 + t.minute


def leg(mk: cb.Mkt, scn: str, d: int, a: int, b: int, side: int) -> float | None:
    """Log return net of costs and swap for side, market in at bar a open, out at bar b open."""
    if a < 0 or b < 0 or b <= a or side == 0:
        return None
    e, x = mk.o[a], mk.o[b]
    cost = cb.half_cost(scn, mk.hm[a], e) + cb.half_cost(scn, mk.hm[b], e)
    nn = cb.nights(int(mk.ts[a]), int(mk.ts[b]))
    sw = nn * (cb.SWAP_LONG if side == 1 else cb.SWAP_SHORT) * e / cb.REF * (scn != "G")
    return side * np.log(x / e) + (sw - float(cost)) / e


def night_day(mk: cb.Mkt, scn: str) -> dict[str, pd.Series]:
    out = {"#2 night long 18:05→08:20": {}, "#2 late night long 02:00→08:20": {},
           "#2 day short 08:20→13:30": {}, "#2 day long 08:20→13:30": {}}
    keys = list(out)
    for d in range(len(mk.days)):
        r = [leg(mk, scn, d, mk.at(d, 1805), mk.at(d, 820), 1),
             leg(mk, scn, d, mk.at(d, 200), mk.at(d, 820), 1),
             leg(mk, scn, d, mk.at(d, 820), mk.at(d, 1330), -1),
             leg(mk, scn, d, mk.at(d, 820), mk.at(d, 1330), 1)]
        for k, v in zip(keys, r):
            if v is not None:
                out[k][mk.days[d]] = v
    return {k: pd.Series(v, dtype=float) for k, v in out.items()}


def fixing(mk: cb.Mkt, scn: str) -> dict[str, pd.Series]:
    """PM fix 15:00 London, AM fix 10:30 London. Side = direction of the 30 minutes before the
    auction (catalog rule) or of the first auction minute; hold 15 minutes after the start."""
    out = {f"#6 {fx} {how}": {} for fx in ("PM", "AM") for how in ("pre-30m", "1st min", "fade 1st min")}
    for d in range(len(mk.days)):
        day = mk.days[d]
        if day.dayofweek > 4:
            continue
        for fx, (hh, mm) in (("PM", (15, 0)), ("AM", (10, 30))):
            t0 = london_in_ny(day, hh, mm)
            h0, m0 = divmod(t0, 100)
            mins = h0 * 60 + m0

            def hhmm(x):
                return (x // 60) * 100 + x % 60

            i_pre, i_last = mk.at(d, hhmm(mins - 30), 2), mk.at(d, hhmm(mins - 1), 2)
            i0, i1 = mk.at(d, t0, 2), mk.at(d, hhmm(mins + 1), 2)
            i15 = mk.at(d, hhmm(mins + 15), 2)
            if min(i_pre, i_last, i0, i1, i15) < 0:
                continue
            s_pre = int(np.sign(mk.o[i_last] - mk.o[i_pre]))
            s_1 = int(np.sign(mk.o[i1] - mk.o[i0]))
            for how, a, side in (("pre-30m", i_last, s_pre), ("1st min", i1, s_1),
                                 ("fade 1st min", i1, -s_1)):
                v = leg(mk, scn, d, a, i15, side)
                if v is not None:
                    out[f"#6 {fx} {how}"][day] = v
    return {k: pd.Series(v, dtype=float) for k, v in out.items()}


def structure_breakout(dd: pd.DataFrame, scn: str, n_in=20, swing=10, sma=200, atr_mult=2.0,
                       giveback_after=3.0) -> pd.DataFrame:
    """#11: long only above SMA200, short only below. Entry next open after a close beyond the
    n_in-day channel. Stop: 2xATR20, then trailed to the swing low/high of the last `swing` days
    (never loosened). 50% rule: once open profit passed giveback_after R, exit on a close that
    gives back half of the best close-to-close profit."""
    slip = cb.SLIP[scn]
    o, h, l, c = (dd[k].to_numpy() for k in "ohlc")
    days = dd.index
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    atr = pd.Series(tr).rolling(20).mean().to_numpy()
    ma = pd.Series(c).rolling(sma).mean().to_numpy()
    hh = pd.Series(h).rolling(n_in).max().shift(1).to_numpy()
    ll = pd.Series(l).rolling(n_in).min().shift(1).to_numpy()
    sl = pd.Series(l).rolling(swing).min().to_numpy()
    sh = pd.Series(h).rolling(swing).max().to_numpy()
    rows = []
    pos, k_in, entry, stop, risk, best = 0, 0, 0.0, 0.0, 0.0, 0.0

    def close(i_out, ex, kind):
        nn = sum(3 if days[j].dayofweek == 3 else 1 for j in range(k_in + 1, i_out + 1))
        k = entry / cb.REF
        sw = nn * (cb.SWAP_LONG if pos == 1 else cb.SWAP_SHORT) * k * (scn != "G")
        cost = 2 * float(cb.half_cost(scn, 600, entry)) + (slip * k if kind else 0)
        rows.append(cb._row(days[k_in], pos, entry, ex, kind, risk, cost, sw))

    for i in range(sma, len(dd) - 1):
        if pos:
            if (pos == 1 and l[i] <= stop) or (pos == -1 and h[i] >= stop):
                close(i, min(stop, o[i]) if pos == 1 else max(stop, o[i]), 1)
                pos = 0
            else:
                prof = pos * (c[i] - entry)
                best = max(best, prof)
                if best >= giveback_after * risk and prof <= 0.5 * best:
                    close(i + 1, o[i + 1], 0)
                    pos = 0
                else:
                    stop = max(stop, sl[i]) if pos == 1 else min(stop, sh[i])
                    continue
        side = 1 if (c[i] > hh[i] and c[i] > ma[i]) else (-1 if (c[i] < ll[i] and c[i] < ma[i]) else 0)
        if side and np.isfinite(atr[i]):
            pos, k_in, entry, best = side, i + 1, o[i + 1], 0.0
            risk = atr_mult * atr[i]
            stop = entry - side * risk
    return pd.DataFrame(rows).set_index("d") if rows else pd.DataFrame(columns=["net_r"])


def ret_line(x: pd.Series) -> str:
    def one(y):
        if len(y) < 20:
            return f"n {len(y)}"
        t = y.mean() / y.std() * np.sqrt(len(y))
        yrs = y.groupby(y.index.year).sum()
        return (f"{y.mean() * 1e4:+.1f} bp (t {t:+.1f}, n {len(y)}, "
                f"{y.sum() / len(yrs) * 100:+.1f}%/yr, years+ {(yrs > 0).sum()}/{len(yrs)})")
    return f"{one(x.loc['2008':'2018'])} | {one(x.loc['2019':'2025'])}"


def r_line(t: pd.DataFrame) -> str:
    def one(y):
        if len(y) < 10:
            return f"n {len(y)}"
        r = y.net_r
        t_ = r.mean() / r.std() * np.sqrt(len(r))
        return f"{r.mean():+.3f}R (t {t_:+.1f}, n {len(r)}, win {(r > 0).mean():.0%})"
    return f"{one(t.loc['2008':'2018'])} | {one(t.loc['2019':'2025'])}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(pathlib.Path.home() / "aegis-data" / "hf-xau"))
    a = ap.parse_args()
    mk = cb.Mkt(minutes(pathlib.Path(a.data)))
    dd = cb.daily_bars(mk)
    print("| Rule | Costs | 2008-2018 | 2019-2025 |\n|---|---|---|---|")
    for s in "GAB":
        for k, v in {**night_day(mk, s), **fixing(mk, s)}.items():
            print(f"| {k} | {s} | {ret_line(v)} |")
    for s in "GAB":
        for gb in (3.0, 99.0):
            for n_in in (20, 55):
                t = structure_breakout(dd, s, n_in=n_in, giveback_after=gb)
                name = f"#11 D1 {n_in}d breakout, swing-10 trail" + (", 50% rule" if gb < 50 else "")
                print(f"| {name} | {s} | {r_line(t)} |")
    fx = {k: v for k, v in fixing(mk, "A").items()}
    print("\nFixing by era (costs A): " + "; ".join(
        f"{k}: 2008-14 {v.loc['2008':'2014'].mean() * 1e4:+.1f} bp, 2015-25 {v.loc['2015':'2025'].mean() * 1e4:+.1f} bp"
        for k, v in fx.items()))


if __name__ == "__main__":
    main()
