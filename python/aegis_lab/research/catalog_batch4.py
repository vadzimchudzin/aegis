"""Catalog batch 4: popular retail setups #21, #23-#27 under the same honest test as batches 1-3
(next-bar entry, stop first when a bar touches stop and target, costs G/A/B, swap, 2008-2018 vs
2019-2025). Intraday setups also require a stop of at least 10% of the 14-day range (catalog rule).
#22 (VWAP / value area) needs real volume, which the CFD minute data does not have: not tested.

    python -m aegis_lab.research.catalog_batch4 [--data DIR]
"""

from __future__ import annotations

import argparse
import pathlib

import numpy as np
import pandas as pd

from . import catalog_bt as cb
from .catalog_batch3 import leg, r_line, ret_line
from .gold_sessions import minutes


def walk(mk: cb.Mkt, scn: str, d: int, j: int, side: int, stop: float, target: float, last: int):
    """Market entry at bar j open, exit on stop/target (stop first) or at bar `last` open."""
    entry = mk.o[j]
    risk = abs(entry - stop)
    if risk <= 0 or side * (target - entry) <= 0:
        return None
    k = entry / cb.REF
    ex, kind, xj = mk.o[last], 0, last
    for i in range(j, last):
        if (side == 1 and mk.l[i] <= stop) or (side == -1 and mk.h[i] >= stop):
            ex, kind, xj = (min(stop, mk.o[i]) if side == 1 else max(stop, mk.o[i])), 1, i
            break
        if (side == 1 and mk.h[i] >= target) or (side == -1 and mk.l[i] <= target):
            ex, kind, xj = target, 2, i
            break
    cost = float(cb.half_cost(scn, mk.hm[j], entry) + cb.half_cost(scn, mk.hm[xj], entry))
    cost += cb.SLIP[scn] * k if kind == 1 else 0
    return cb._row(mk.days[d], side, entry, ex, kind, risk, cost)


def frame(rows):
    rows = [r for r in rows if r is not None]
    return pd.DataFrame(rows).set_index("d") if rows else pd.DataFrame(columns=["net_r"])


def sweep(mk: cb.Mkt, scn: str, min_stop=0.10):
    """#24: Asia range 20:00-01:00. 02:00-11:00, a 5-minute bar wicks beyond it and closes back
    inside -> fade at the next open, stop beyond the wick, target 2R, out at 16:00."""
    rows = []
    for d in range(len(mk.days)):
        a, b, w1, x = mk.at(d, 2000), mk.at(d, 100), mk.at(d, 1100), mk.at(d, 1600)
        if min(a, b, w1, x) < 0:
            continue
        hi, lo = mk.h[a:b].max(), mk.l[a:b].min()
        for s in range(b + 60, w1 - 5, 5):
            h5, l5, c5 = mk.h[s:s + 5].max(), mk.l[s:s + 5].min(), mk.c[s + 4]
            side = -1 if (h5 > hi and c5 < hi) else (1 if (l5 < lo and c5 > lo) else 0)
            if not side:
                continue
            j = s + 5
            stop = h5 if side == -1 else l5
            if abs(mk.o[j] - stop) < min_stop * mk.adr14[d]:
                break
            risk = abs(mk.o[j] - stop)
            rows.append(walk(mk, scn, d, j, side, stop, mk.o[j] + side * 2 * risk, x))
            break
    return frame(rows)


def silver_bullet(mk: cb.Mkt, scn: str, min_stop=0.10):
    """#23: 10:00-11:00 NY. First 5-minute three-bar fair value gap; limit at the gap middle for
    30 minutes; stop beyond bar 1; target 2R; out at 16:00."""
    mk.o = mk.o.copy()
    rows = []
    for d in range(len(mk.days)):
        w0, w1, x = mk.at(d, 1000), mk.at(d, 1100), mk.at(d, 1600)
        if min(w0, w1, x) < 0:
            continue
        bars = [(mk.h[s:s + 5].max(), mk.l[s:s + 5].min()) for s in range(w0, w1, 5)]
        for k in range(2, len(bars)):
            (h1, l1), (h3, l3) = bars[k - 2], bars[k]
            side = 1 if l3 > h1 else (-1 if h3 < l1 else 0)
            if not side:
                continue
            mid = (l3 + h1) / 2 if side == 1 else (h3 + l1) / 2
            stop = l1 if side == 1 else h1
            if abs(mid - stop) < min_stop * mk.adr14[d]:
                break
            j0 = w0 + 5 * (k + 1)
            fill = next((i for i in range(j0, min(j0 + 30, x))
                         if (side == 1 and mk.l[i] <= mid) or (side == -1 and mk.h[i] >= mid)), None)
            if fill is not None:
                # limit fill at mid: emulate by a synthetic open at mid on the fill bar
                o_saved = mk.o[fill]
                mk.o[fill] = mid if side * (o_saved - mid) > 0 else o_saved
                risk = abs(mk.o[fill] - stop)
                rows.append(walk(mk, scn, d, fill, side, stop, mk.o[fill] + side * 2 * risk, x))
                mk.o[fill] = o_saved
            break
    return frame(rows)


def daily_rules(dd: pd.DataFrame, scn: str):
    o, h, l, c = (dd[k].to_numpy() for k in "ohlc")
    days = dd.index
    sma200 = pd.Series(c).rolling(200).mean().to_numpy()
    sma5 = pd.Series(c).rolling(5).mean().to_numpy()
    diff = np.diff(c, prepend=np.nan)
    up = pd.Series(np.clip(diff, 0, None)).ewm(alpha=0.5, adjust=False).mean()
    dn = pd.Series(np.clip(-diff, 0, None)).ewm(alpha=0.5, adjust=False).mean()
    rsi2 = (100 - 100 / (1 + up / dn)).to_numpy()

    def trade(i_in, i_out, side):
        e, x = o[i_in], o[i_out]
        nn = sum(3 if days[j].dayofweek == 3 else 1 for j in range(i_in + 1, i_out + 1))
        k = e / cb.REF
        sw = nn * (cb.SWAP_LONG if side == 1 else cb.SWAP_SHORT) * k * (scn != "G")
        cost = 2 * float(cb.half_cost(scn, 600, e))
        return side * np.log(x / e) + (sw - cost) / e

    rsi_out, i = {}, 200
    while i < len(dd) - 2:
        if c[i] > sma200[i] and rsi2[i] < 10:
            j = i + 1
            while j < len(dd) - 1 and not (c[j] > sma5[j] or rsi2[j] > 70):
                j += 1
            rsi_out[days[i + 1]] = trade(i + 1, min(j + 1, len(dd) - 1), 1)
            i = j + 1
        else:
            i += 1

    soup = []
    lo20 = pd.Series(l).rolling(20).min().shift(1).to_numpy()
    hi20 = pd.Series(h).rolling(20).max().shift(1).to_numpy()
    for i in range(25, len(dd) - 4):
        for side, prev, cond in ((1, lo20[i], l[i] < lo20[i] and c[i] > lo20[i]),
                                 (-1, hi20[i], h[i] > hi20[i] and c[i] < hi20[i])):
            if not cond:
                continue
            arg = (np.argmin(l[i - 20:i]) if side == 1 else np.argmax(h[i - 20:i]))
            if 20 - arg < 4:
                continue
            entry, stop = o[i + 1], (l[i] if side == 1 else h[i])
            risk = side * (entry - stop)
            if risk <= 0:
                continue
            target, ex, kind, k_out = entry + side * 2 * risk, o[min(i + 4, len(dd) - 1)], 0, i + 4
            for j in range(i + 1, min(i + 4, len(dd))):
                if (side == 1 and l[j] <= stop) or (side == -1 and h[j] >= stop):
                    ex, kind, k_out = stop, 1, j
                    break
                if (side == 1 and h[j] >= target) or (side == -1 and l[j] <= target):
                    ex, kind, k_out = target, 2, j
                    break
            k = entry / cb.REF
            nn = sum(3 if days[t].dayofweek == 3 else 1 for t in range(i + 2, k_out + 1))
            sw = nn * (cb.SWAP_LONG if side == 1 else cb.SWAP_SHORT) * k * (scn != "G")
            cost = 2 * float(cb.half_cost(scn, 600, entry)) + (cb.SLIP[scn] * k if kind == 1 else 0)
            soup.append(cb._row(days[i + 1], side, entry, ex, kind, risk, cost, sw))
    return pd.Series(rsi_out, dtype=float), frame(soup)


def hourly_rules(mk: cb.Mkt, scn: str):
    """#26 Bollinger(20,2) H1 fade, exit at the middle band or after 10 hours.
    #27 buy after a 0.5% one-hour drop, only once the next hour closes up; hold 4 hours."""
    ts = pd.to_datetime(mk.ts * 60_000_000_000)
    hour = pd.Series(np.arange(len(mk.ts)), index=ts).groupby(ts.floor("h")).first()
    first = hour.to_numpy()
    nxt = np.append(first[1:], len(mk.ts))
    c = mk.c[nxt - 1]
    o = mk.o[first]
    mid = pd.Series(c).rolling(20).mean().to_numpy()
    sd = pd.Series(c).rolling(20).std().to_numpy()

    bb, drop = {}, {}
    i = 21
    while i < len(first) - 11:
        side = 1 if c[i] < mid[i] - 2 * sd[i] else (-1 if c[i] > mid[i] + 2 * sd[i] else 0)
        if side:
            j = i + 1
            while j < i + 10 and side * (c[j] - mid[j]) < 0:
                j += 1
            v = leg(mk, scn, mk.code[first[i + 1]], first[i + 1], first[j + 1], side)
            if v is not None:
                bb[ts[first[i + 1]]] = v
            i = j + 1
            continue
        i += 1
    for i in range(1, len(first) - 6):
        if (c[i] - o[i]) / o[i] <= -0.005 and c[i + 1] > o[i + 1]:
            v = leg(mk, scn, mk.code[first[i + 2]], first[i + 2], first[i + 6], 1)
            if v is not None:
                drop[ts[first[i + 2]]] = v
    return pd.Series(bb, dtype=float), pd.Series(drop, dtype=float)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(pathlib.Path.home() / "aegis-data" / "hf-xau"))
    a = ap.parse_args()
    mk = cb.Mkt(minutes(pathlib.Path(a.data)))
    dd = cb.daily_bars(mk)
    print("| Rule | Costs | 2008-2018 | 2019-2025 |\n|---|---|---|---|")
    for s in "GAB":
        rsi, soup = daily_rules(dd, s)
        bb, drop = hourly_rules(mk, s)
        print(f"| #21 RSI(2) D1 pullback | {s} | {ret_line(rsi)} |")
        print(f"| #26 Bollinger H1 fade | {s} | {ret_line(bb)} |")
        print(f"| #27 buy after 0.5% hour drop + green hour | {s} | {ret_line(drop)} |")
        print(f"| #25 Turtle Soup D1 | {s} | {r_line(soup)} |")
        print(f"| #24 Asia-range sweep fade | {s} | {r_line(sweep(mk, s))} |")
        print(f"| #23 Silver Bullet 10-11 FVG | {s} | {r_line(silver_bullet(mk, s))} |")


if __name__ == "__main__":
    main()
