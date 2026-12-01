"""Backtest of the strategy catalog, first batch: session effects (1, 4, 5) and breakouts (7-11, 13).

Data   XAUUSD CFD 1-minute bars 2008-01 .. 2025-02 (Hugging Face, server = NY + 7 h), times in New York.
Split  2008-2018 is in-sample (variants may be chosen there), 2019-2025 is out-of-sample.
Fills  market orders at the open of the next minute; stop orders at the level (or the open if price
       gapped through it) plus slippage; a minute that touches stop and target counts as the stop;
       no target is taken in the entry minute; if both OCO legs trigger in one minute the day is a
       full loss at the wider leg.
Costs  G = none (gross).
       A = RoboForex Prime price list: $0.12/oz round trip, $0.03 slippage on every stop fill.
       B = Dukascopy median spread by time of day (measured Oct 2026: $0.56 most of the day, $0.81
           18:05-18:30, $1.87 18:00-18:05, $0.67 at 16:55, $0.72 at 08:30), $0.05 slippage on stops.
       Swap on positions held over 17:00 NY: long -$0.60/oz, short +$0.19/oz, triple on Wednesday.
       All dollar costs were measured with gold at $4150 and are scaled to the price of the day,
       so they stay the same share of price across 2008-2025.
Output R per trade (risk = entry to initial stop), t-stat, profit factor, win rate, %/yr at 0.5% risk
       per trade (sum of R, no compounding); session effects in bp per trade and %/yr at 1x notional.

    python -m aegis_lab.research.catalog_bt [--data DIR]
"""

from __future__ import annotations

import argparse
import pathlib

import numpy as np
import pandas as pd
from numba import njit

from .gold_sessions import minutes

SLIP = {"A": 0.03, "B": 0.05, "G": 0.0}
SWAP_LONG, SWAP_SHORT = -0.60, 0.19
REF = 4150.0  # gold price when the spread and swap were measured (Oct 2026)
IS, OOS = ("2008", "2018"), ("2019", "2025")


def half_cost(scn: str, hm: np.ndarray | int, px: float = REF) -> np.ndarray:
    """Half the round-trip cost in $/oz for an order at New York minute-of-day hm, scaled from
    today's dollar costs (gold at REF) to the price px, so a cost is a fixed share of price."""
    hm = np.asarray(hm)
    k = px / REF
    if scn == "G":
        return np.zeros(hm.shape)
    if scn == "A":
        return np.full(hm.shape, 0.06 * k)
    s = np.full(hm.shape, 0.56)
    s = np.where((hm >= 1080) & (hm < 1085), 1.87, s)
    s = np.where((hm >= 1085) & (hm < 1110), 0.81, s)
    s = np.where((hm >= 1015) & (hm < 1020), 0.67, s)
    s = np.where((hm >= 510) & (hm < 515), 0.72, s)
    return s / 2 * k


# ---------------------------------------------------------------- market frame


class Mkt:
    def __init__(self, m: pd.DataFrame):
        self.ts = m.index.values.astype("datetime64[m]").astype(np.int64)
        self.o, self.h, self.l, self.c = (m[k].to_numpy(np.float64) for k in "ohlc")
        idx = m.index
        self.hm = (idx.hour * 60 + idx.minute).to_numpy()
        sess = (idx + pd.Timedelta(hours=7)).normalize()
        self.sess = sess
        codes, uniq = pd.factorize(sess, sort=True)
        self.days = pd.DatetimeIndex(uniq)
        self.code = codes
        starts = np.searchsorted(codes, np.arange(len(uniq)))
        self.start = starts
        self.end = np.append(starts[1:], len(codes))
        g = pd.DataFrame({"h": self.h, "l": self.l, "s": codes}).groupby("s")
        rng = (g.h.max() - g.l.min()).to_numpy()
        self.adr14 = pd.Series(rng).rolling(14).mean().shift(1).to_numpy()
        self.wed_ny = idx.dayofweek.to_numpy()

    def at(self, d: int, hhmm: int, tol: int = 10) -> int:
        """Index of the first bar at/after NY time hhmm in session d, or -1."""
        day = self.days[d]
        hh, mm = divmod(hhmm, 100)
        t = day + pd.Timedelta(hours=hh, minutes=mm)
        if hh >= 17:
            t -= pd.Timedelta(days=1)
        target = np.int64(t.value // 60_000_000_000)
        i = int(np.searchsorted(self.ts, target))
        if i >= len(self.ts) or self.ts[i] - target > tol or self.code[i] != d:
            return -1
        return i


def nights(ts_in: int, ts_out: int) -> int:
    """Swap nights between two NY minute stamps: 17:00 NY crossings, Wednesday counts 3."""
    a = pd.Timestamp(ts_in * 60_000_000_000)
    b = pd.Timestamp(ts_out * 60_000_000_000)
    n = 0
    t = (a - pd.Timedelta(hours=17)).normalize() + pd.Timedelta(hours=17)
    if t <= a:
        t += pd.Timedelta(days=1)
    while t <= b:
        dow = t.dayofweek
        if dow < 5:
            n += 3 if dow == 2 else 1
        t += pd.Timedelta(days=1)
    return n


# ---------------------------------------------------------------- core simulators


@njit(cache=True)
def _manage(o, h, l, i0, iend, side, entry, stop, target, be_r):
    """Run a position from bar i0 to iend. Returns (exit price, kind, exit index).
    kind 0 time, 1 stop, 2 target."""
    risk = abs(entry - stop)
    cur = stop
    for i in range(i0, iend):
        if side == 1:
            if i > i0 and o[i] <= cur:
                return o[i], 1, i
            if l[i] <= cur:
                return cur, 1, i
            if i > i0 and h[i] >= target:
                return target, 2, i
            if be_r > 0 and h[i] >= entry + be_r * risk and cur < entry:
                cur = entry
        else:
            if i > i0 and o[i] >= cur:
                return o[i], 1, i
            if h[i] >= cur:
                return cur, 1, i
            if i > i0 and l[i] <= target:
                return target, 2, i
            if be_r > 0 and l[i] <= entry - be_r * risk and cur > entry:
                cur = entry
    return o[iend], 0, iend


@njit(cache=True)
def _oco(o, h, l, ia, ib, hi, lo, allow_long, allow_short):
    """First bar in [ia, ib) whose range reaches hi (long) or lo (short). (index, side, fill)."""
    for i in range(ia, ib):
        up = allow_long and h[i] >= hi
        dn = allow_short and l[i] <= lo
        if up and dn:
            return i, 9, 0.0
        if up:
            return i, 1, max(hi, o[i])
        if dn:
            return i, -1, min(lo, o[i])
    return -1, 0, 0.0


def _row(d, side, entry, exit_, kind, risk, cost_rt, swap=0.0):
    gross = side * (exit_ - entry)
    return {"d": d, "side": side, "entry": entry, "risk": risk, "kind": kind,
            "gross_r": gross / risk, "net_r": (gross - cost_rt + swap) / risk}


def range_breakout(mk: Mkt, scn: str, r0: int, r1: int, w1: int, x: int, target_r: float,
                   be_r: float = 0.0, cap_pct: float | None = None, band: tuple | None = None,
                   buffer_pct: float = 0.0, min_stop_adr: float = 0.0) -> pd.DataFrame:
    """Range from NY r0 to r1 (hhmm), OCO stop orders until w1, exit at x. Stop = other side."""
    slip0 = SLIP[scn]
    rows = []
    for d in range(len(mk.days)):
        a, b, wi, xi = mk.at(d, r0), mk.at(d, r1), mk.at(d, w1, 30), mk.at(d, x, 30)
        if min(a, b, wi, xi) < 0 or b - a < 0.6 * _mins(r0, r1) or not (b <= wi <= xi):
            continue
        hi, lo = mk.h[a:b].max(), mk.l[a:b].min()
        rng = hi - lo
        px = mk.o[b]
        if rng <= 0 or (band and not band[0] <= rng / px * 100 <= band[1]):
            continue
        buf = buffer_pct / 100 * px
        i, side, fill = _oco(mk.o, mk.h, mk.l, b, wi, hi + buf, lo - buf, True, True)
        if i < 0:
            continue
        k = px / REF
        slip = slip0 * k
        cost = half_cost(scn, mk.hm[i], px) + half_cost(scn, mk.hm[xi], px) + slip
        if side == 9:
            if min_stop_adr and not rng >= min_stop_adr * mk.adr14[d]:
                continue
            rows.append({"d": mk.days[d], "side": 0, "entry": px, "risk": rng, "kind": 1,
                         "gross_r": -1.0, "net_r": -1.0 - (cost + slip) / rng})
            continue
        stop = lo - buf if side == 1 else hi + buf
        if cap_pct is not None and abs(fill - stop) > cap_pct / 100 * fill:
            stop = fill - side * cap_pct / 100 * fill
        risk = abs(fill - stop)
        if risk <= 0 or (min_stop_adr and not risk >= min_stop_adr * mk.adr14[d]):
            continue
        tgt = fill + side * target_r * risk
        ex, kind, xj = _manage(mk.o, mk.h, mk.l, i, xi, side, fill, stop, tgt, be_r)
        c = (float(cost) + float(half_cost(scn, mk.hm[xj], px) - half_cost(scn, mk.hm[xi], px))
             + (slip if kind == 1 else 0.0))
        rows.append(_row(mk.days[d], side, fill, ex, kind, risk, c))
    return pd.DataFrame(rows).set_index("d") if rows else pd.DataFrame()


def _mins(a: int, b: int) -> int:
    m = (b // 100 * 60 + b % 100) - (a // 100 * 60 + a % 100)
    return m if m > 0 else m + 1440


def williams(mk: Mkt, scn: str, k: float, trend: bool) -> pd.DataFrame:
    """Open (18:05) +/- k x yesterday's range, stop at the open, exit 16:30, one trade a session."""
    slip0 = SLIP[scn]
    g = pd.DataFrame({"h": mk.h, "l": mk.l, "c": mk.c, "s": mk.code}).groupby("s")
    prev_rng = (g.h.max() - g.l.min()).shift(1).to_numpy()
    close = g.c.last()
    up = (close > close.shift(20)).shift(1).to_numpy()
    rows = []
    for d in range(21, len(mk.days)):
        a, xi = mk.at(d, 1805), mk.at(d, 1630)
        if a < 0 or xi < 0 or not prev_rng[d] > 0:
            continue
        op = mk.o[a]
        dist = k * prev_rng[d]
        al, ash = (bool(up[d]), not bool(up[d])) if trend else (True, True)
        i, side, fill = _oco(mk.o, mk.h, mk.l, a, xi, op + dist, op - dist, al, ash)
        if i < 0:
            continue
        slip = slip0 * op / REF
        cost = half_cost(scn, mk.hm[i], op) + half_cost(scn, 1630, op) + slip
        if side == 9:
            rows.append({"d": mk.days[d], "side": 0, "entry": op, "risk": dist, "kind": 1,
                         "gross_r": -1.0, "net_r": -1.0 - (cost + slip) / dist})
            continue
        stop = op
        risk = abs(fill - stop)
        ex, kind, xj = _manage(mk.o, mk.h, mk.l, i, xi, side, fill, stop,
                               fill + side * 100 * risk, 0.0)
        c = (float(cost) + float(half_cost(scn, mk.hm[xj], op) - half_cost(scn, 1630, op))
             + (slip if kind == 1 else 0.0))
        rows.append(_row(mk.days[d], side, fill, ex, kind, risk, c))
    return pd.DataFrame(rows).set_index("d")


def donchian_m15(m: pd.DataFrame, scn: str, n: int, vol_filter: bool, atr_mult: float = 3.0
                 ) -> pd.DataFrame:
    """M15 close beyond the N-bar channel -> enter next bar open. Exit on the N/2 channel
    (close-based, next open) or a 3xATR14 initial stop. No entries 16:30-18:30 NY."""
    slip = SLIP[scn]
    q = m.resample("15min").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()
    o, h, l, c = (q[k].to_numpy() for k in "ohlc")
    ts = q.index.values.astype("datetime64[m]").astype(np.int64)
    hm = (q.index.hour * 60 + q.index.minute).to_numpy()
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    atr = pd.Series(tr).rolling(14).mean().to_numpy()
    med = pd.Series(atr).rolling(20 * 92, min_periods=500).median().shift(1).to_numpy()
    hh = pd.Series(h).rolling(n).max().shift(1).to_numpy()
    ll = pd.Series(l).rolling(n).min().shift(1).to_numpy()
    hx = pd.Series(h).rolling(n // 2).max().shift(1).to_numpy()
    lx = pd.Series(l).rolling(n // 2).min().shift(1).to_numpy()
    rows = []
    pos = 0
    entry = stop = risk = 0.0
    t_in = 0
    i_in = 0
    blocked = (hm >= 990) & (hm < 1110)
    for i in range(max(n, 30), len(q) - 1):
        if pos != 0:
            hit = (l[i] <= stop) if pos == 1 else (h[i] >= stop)
            exit_px, kind = None, 0
            if hit:
                exit_px = (min(stop, o[i]) if pos == 1 else max(stop, o[i]))
                kind = 1
            elif (pos == 1 and c[i] < lx[i]) or (pos == -1 and c[i] > hx[i]):
                exit_px = o[i + 1]
            if exit_px is not None:
                t_out = ts[i] if kind == 1 else ts[i + 1]
                nn = nights(t_in, t_out)
                k = entry / REF
                sw = nn * (SWAP_LONG if pos == 1 else SWAP_SHORT) * k * (scn != "G")
                hmo = hm[i] if kind == 1 else hm[i + 1]
                cost = (float(half_cost(scn, hm[i_in], entry) + half_cost(scn, hmo, entry))
                        + (slip * k if kind else 0))
                rows.append(_row(pd.Timestamp(t_in * 60_000_000_000).normalize(), pos, entry,
                                 exit_px, kind, risk, cost, sw))
                pos = 0
            if pos != 0:
                continue
        if blocked[i + 1] or not np.isfinite(atr[i]) or not np.isfinite(hh[i]):
            continue
        if vol_filter and not (np.isfinite(med[i]) and atr[i] > med[i]):
            continue
        side = 1 if c[i] > hh[i] else (-1 if c[i] < ll[i] else 0)
        if side == 0:
            continue
        pos, entry = side, o[i + 1]
        risk = atr_mult * atr[i]
        stop = entry - side * risk
        t_in, i_in = ts[i + 1], i + 1
    if pos != 0:  # position still open at the end of the data: stop on the last bar, else close
        j = len(q) - 1
        hit = (l[j] <= stop) if pos == 1 else (h[j] >= stop)
        exit_px = (min(stop, o[j]) if pos == 1 else max(stop, o[j])) if hit else c[j]
        kind = 1 if hit else 0
        k = entry / REF
        sw = nights(t_in, ts[j]) * (SWAP_LONG if pos == 1 else SWAP_SHORT) * k * (scn != "G")
        cost = (float(half_cost(scn, hm[i_in], entry) + half_cost(scn, hm[j], entry))
                + (slip * k if kind else 0))
        rows.append(_row(pd.Timestamp(t_in * 60_000_000_000).normalize(), pos, entry, exit_px,
                         kind, risk, cost, sw))
    return pd.DataFrame(rows).set_index("d")


def daily_bars(mk: Mkt) -> pd.DataFrame:
    df = pd.DataFrame({"o": mk.o, "h": mk.h, "l": mk.l, "c": mk.c, "s": mk.code})
    g = df.groupby("s")
    d = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last()})
    d.index = mk.days
    return d


def turtle_regime(dd: pd.DataFrame, scn: str, n_in=20, n_out=10, sma=200, atr_mult=2.0
                  ) -> pd.DataFrame:
    """Daily: close beyond the 20-day channel in the SMA200 direction -> next open. Exit on a close
    beyond the 10-day channel (next open) or the 2xATR20 initial stop (intraday)."""
    slip = SLIP[scn]
    o, h, l, c = (dd[k].to_numpy() for k in "ohlc")
    days = dd.index
    tr = np.maximum(h - l, np.maximum(abs(h - np.roll(c, 1)), abs(l - np.roll(c, 1))))
    atr = pd.Series(tr).rolling(20).mean().to_numpy()
    ma = pd.Series(c).rolling(sma).mean().to_numpy()
    hh = pd.Series(h).rolling(n_in).max().shift(1).to_numpy()
    ll = pd.Series(l).rolling(n_in).min().shift(1).to_numpy()
    hx = pd.Series(l).rolling(n_out).min().shift(1).to_numpy()
    lx = pd.Series(h).rolling(n_out).max().shift(1).to_numpy()
    rows = []
    pos, k_in, entry, stop, risk = 0, 0, 0.0, 0.0, 0.0
    for i in range(sma, len(dd) - 1):
        if pos:
            ex, kind = None, 0
            if (pos == 1 and l[i] <= stop) or (pos == -1 and h[i] >= stop):
                ex, kind, k_out = (min(stop, o[i]) if pos == 1 else max(stop, o[i])), 1, i
            elif (pos == 1 and c[i] < hx[i]) or (pos == -1 and c[i] > lx[i]):
                ex, k_out = o[i + 1], i + 1
            if ex is not None:
                nn = sum(3 if days[j].dayofweek == 3 else 1 for j in range(k_in + 1, k_out + 1))
                k = entry / REF
                sw = nn * (SWAP_LONG if pos == 1 else SWAP_SHORT) * k * (scn != "G")
                cost = 2 * float(half_cost(scn, 600, entry)) + (slip * k if kind else 0)
                rows.append(_row(days[k_in], pos, entry, ex, kind, risk, cost, sw))
                pos = 0
            if pos:
                continue
        side = 1 if (c[i] > hh[i] and c[i] > ma[i]) else (-1 if (c[i] < ll[i] and c[i] < ma[i]) else 0)
        if side:
            pos, k_in, entry = side, i + 1, o[i + 1]
            risk = atr_mult * atr[i]
            stop = entry - side * risk
    if pos:  # position still open at the end of the data: stop on the last day, else close
        j = len(dd) - 1
        hit = (pos == 1 and l[j] <= stop) or (pos == -1 and h[j] >= stop)
        ex = (min(stop, o[j]) if pos == 1 else max(stop, o[j])) if hit else c[j]
        nn = sum(3 if days[x].dayofweek == 3 else 1 for x in range(k_in + 1, j + 1))
        k = entry / REF
        sw = nn * (SWAP_LONG if pos == 1 else SWAP_SHORT) * k * (scn != "G")
        cost = 2 * float(half_cost(scn, 600, entry)) + (slip * k if hit else 0)
        rows.append(_row(days[k_in], pos, entry, ex, int(hit), risk, cost, sw))
    return pd.DataFrame(rows).set_index("d")


# ---------------------------------------------------------------- session effects (returns)


def timed(mk: Mkt, scn: str, enter: int, leave: int, day_ok, next_day: bool = False,
          side_fn=None) -> pd.Series:
    """Return per trade (log, net) for a position opened at NY enter and closed at NY leave."""
    out = {}
    for d in range(len(mk.days)):
        if not day_ok(mk.days[d]):
            continue
        a = mk.at(d, enter)
        b = mk.at(d + 1 if next_day else d, leave) if (d + 1 < len(mk.days) or not next_day) else -1
        if a < 0 or b < 0 or b <= a:
            continue
        side = 1 if side_fn is None else side_fn(d, a)
        if side == 0:
            continue
        e, x = mk.o[a], mk.o[b]
        cost = half_cost(scn, mk.hm[a], e) + half_cost(scn, mk.hm[b], e)
        nn = nights(int(mk.ts[a]), int(mk.ts[b]))
        sw = nn * (SWAP_LONG if side == 1 else SWAP_SHORT) * e / REF * (scn != "G")
        out[mk.days[d]] = side * np.log(x / e) + (sw - float(cost)) / e
    return pd.Series(out, dtype=float)


# ---------------------------------------------------------------- reporting


def r_stats(t: pd.DataFrame, lo: str, hi: str) -> dict:
    x = t.loc[lo:hi]
    if len(x) < 5:
        return {"n": len(x)}
    r = x.net_r
    years = (int(hi) - int(lo) + 1) if hi != "2025" else (int("2024") - int(lo) + 1 + 2 / 12)
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    eq = r.cumsum()
    dd = (eq.cummax().clip(lower=0) - eq).max()
    return {"n": len(x), "gross": x.gross_r.mean(), "net": r.mean(),
            "t": r.mean() / r.std() * np.sqrt(len(r)) if r.std() > 0 else 0,
            "pf": pos / neg if neg > 0 else np.inf, "win": (r > 0).mean(),
            "yr": r.sum() * 0.5 / years, "dd": dd * 0.5,
            "up_years": int((r.groupby(r.index.year).sum() > 0).sum()),
            "years": r.index.year.nunique()}


def ret_stats(s: pd.Series, lo: str, hi: str) -> dict:
    x = s.loc[lo:hi]
    if len(x) < 5:
        return {"n": len(x)}
    years = (int(hi) - int(lo) + 1) if hi != "2025" else (int("2024") - int(lo) + 1 + 2 / 12)
    return {"n": len(x), "bp": x.mean() * 1e4, "t": x.mean() / x.std() * np.sqrt(len(x)),
            "yr": x.sum() * 100 / years, "win": (x > 0).mean(),
            "up_years": int((x.groupby(x.index.year).sum() > 0).sum()),
            "years": x.index.year.nunique()}


def fmt_r(s: dict) -> str:
    if s.get("n", 0) < 5:
        return f"n {s.get('n', 0)}"
    return (f"{s['net']:+.3f}R (t {s['t']:+.1f}, n {s['n']}, PF {s['pf']:.2f}, "
            f"{s['yr']:+.1f}%/yr, DD {s['dd']:.0f}%, years+ {s['up_years']}/{s['years']})")


def fmt_ret(s: dict) -> str:
    if s.get("n", 0) < 5:
        return f"n {s.get('n', 0)}"
    return (f"{s['bp']:+.1f} bp (t {s['t']:+.1f}, n {s['n']}, {s['yr']:+.1f}%/yr, "
            f"years+ {s['up_years']}/{s['years']})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(pathlib.Path.home() / "aegis-data" / "hf-xau"))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    data = pathlib.Path(a.data)
    m = minutes(data)
    mk = Mkt(m)
    fomc = set(pd.to_datetime(pd.read_csv(data / "fomc_2008_2025.csv").date))
    only = set(a.only.split(",")) if a.only else None

    def want(k):
        return only is None or k in only

    if want("time"):
        print("## Session effects (net return per trade)\n")
        print("| # | Rule | Costs | 2008-2018 | 2019-2025 |\n|---|---|---|---|---|")
        prev = {d: (mk.days[i - 1] if i else None) for i, d in enumerate(mk.days)}
        is_fomc = lambda d: d in fomc  # noqa: E731
        day_before = lambda d: (d + pd.offsets.BDay(1)) in fomc  # noqa: E731

        def follow(d, a):
            i0, i1 = mk.at(d, 1400), mk.at(d, 1430)
            return int(np.sign(mk.o[i1] - mk.o[i0])) if i0 >= 0 and i1 >= 0 else 0

        tests = [
            ("1", "Asia long 18:30 -> 02:00, Mon-Thu evenings",
             lambda s: timed(mk, s, 1830, 200, lambda d: d.dayofweek in (1, 2, 3, 4))),
            ("1", "Asia long 18:05 -> 02:00 (original)",
             lambda s: timed(mk, s, 1805, 200, lambda d: d.dayofweek in (1, 2, 3, 4))),
            ("4", "Pre-FOMC long 02:00 -> 13:55",
             lambda s: timed(mk, s, 200, 1355, is_fomc)),
            ("4", "Pre-FOMC long 14:00 day before -> 13:55",
             lambda s: timed(mk, s, 1400, 1355, day_before, next_day=True)),
            ("5", "Post-FOMC follow 14:30 -> 14:00 next day",
             lambda s: timed(mk, s, 1430, 1400, is_fomc, next_day=True, side_fn=follow)),
        ]
        del prev
        for num, name, fn in tests:
            for scn in "GAB":
                r = fn(scn)
                print(f"| {num} | {name} | {scn} | {fmt_ret(ret_stats(r, *IS))} | "
                      f"{fmt_ret(ret_stats(r, *OOS))} |")
        print()

    variants = []
    if want("7"):
        variants += [
            ("7", "London breakout MQL5 (range 20:00-01:00, 0.3-1.6% band, cap 0.6%, 2.5R, BE 1.5R)",
             lambda s: range_breakout(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6, (0.3, 1.6), 0.02)),
            ("7", "same, no band filter",
             lambda s: range_breakout(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6, None, 0.02)),
        ]
    if want("8"):
        variants += [
            ("8", "London 30-min (03:00-03:30), 2R, exit 16:00",
             lambda s: range_breakout(mk, s, 300, 330, 1200, 1600, 2.0)),
            ("8", "same, stop >= 10% ADR14",
             lambda s: range_breakout(mk, s, 300, 330, 1200, 1600, 2.0, min_stop_adr=0.10)),
        ]
    if want("9"):
        for n, w in ((1, 1000), (15, 1200), (30, 1200), (60, 1200), (180, 1530)):
            r1 = 930 + (n // 60) * 100 + n % 60
            variants.append(("9", f"NY ORB {n} min, 2R, exit 16:00",
                             lambda s, r1=r1, w=w: range_breakout(mk, s, 930, r1, w, 1600, 2.0)))
    if want("10"):
        for n in (20, 55):
            for vf in (False, True):
                variants.append(("10", f"Donchian M15 N={n}{' + ATR filter' if vf else ''}",
                                 lambda s, n=n, vf=vf: donchian_m15(m, s, n, vf)))
    if want("11"):
        dd = daily_bars(mk)
        variants.append(("11", "Daily 20/10 breakout with SMA200 regime, 2xATR stop",
                         lambda s: turtle_regime(dd, s)))
    if want("13"):
        for k in (0.5, 0.7):
            for tf in (False, True):
                variants.append(("13", f"Williams k={k}{' + 20d trend' if tf else ''}",
                                 lambda s, k=k, tf=tf: williams(mk, s, k, tf)))

    if variants:
        print("## Breakouts (net R per trade; %/yr at 0.5% risk per trade)\n")
        print("| # | Rule | Costs | gross R IS / OOS | 2008-2018 net | 2019-2025 net |")
        print("|---|---|---|---|---|---|")
        for num, name, fn in variants:
            for scn in "AB":
                t = fn(scn)
                if t.empty:
                    print(f"| {num} | {name} | {scn} | no trades | | |")
                    continue
                si, so = r_stats(t, *IS), r_stats(t, *OOS)
                g = f"{si.get('gross', np.nan):+.3f} / {so.get('gross', np.nan):+.3f}"
                print(f"| {num} | {name} | {scn} | {g} | {fmt_r(si)} | {fmt_r(so)} |", flush=True)


if __name__ == "__main__":
    main()
