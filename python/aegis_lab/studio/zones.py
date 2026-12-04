"""G3Po liquidity zones, the same algorithm as GOLD-3Po's market-engine.js, in Python.

The studio needs zones on years of history for backtests and the parameter search, and the live
trader must see exactly the zones the backtest saw. So the trader and the backtest both call
`detect()` here; tests check it against the JavaScript original on real candles.

Input bars are dicts {t, o, h, l, c, volume?} with t in UTC epoch seconds (G3Po buckets days,
sessions and weeks by UTC). The newest bar is treated as still forming, as in G3Po.
`strength` is a 0..1 ranking score, not a probability.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Dict, List, Optional

DEFAULTS = dict(minZones=3, maxZones=7, pivotWidth=2, atrPeriod=14, clusterAtr=0.35, zoneWidthAtr=0.15,
                maxDistanceAtr=15.0, reactionBars=6, usePriorDay=True, useSessions=True, useWeek=True,
                useHigherTf=True, useVolume=True)
HOUR = 3600
INF = math.inf


def _jround(x: float) -> float:  # JavaScript Math.round
    return math.floor(x + 0.5)


def _fixed(x: float, n: int) -> float:
    return float(f"{x:.{n}f}")


def _score(f: dict) -> float:
    return (0.18 * f["touches"] + 0.18 * f["reaction"] + 0.20 * f["measured"] + 0.12 * f["confluence"]
            + 0.12 * f["recency"] + 0.07 * f["volume"] + 0.05 * f["freshness"] + 0.08 * f["proximity"])


def _vol(b) -> float:
    v = b.get("volume") or 0
    if v > 0:
        return v
    tc = b.get("tickCount") or 0
    return tc if tc > 0 else 0


def _atr(bars, period) -> float:
    ranges = []
    for i, b in enumerate(bars):
        p = bars[i - 1] if i else None
        ranges.append(max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])) if p else b["h"] - b["l"])
    recent = [r for r in ranges[-period:] if r > 0]
    return sum(recent) / len(recent) if recent else 0.0


def _median(values) -> float:
    v = sorted(values)
    return v[len(v) // 2] if v else 0.0


def reactions(bars, zone, atr, horizon=12, reaction_atr=0.5, break_atr=0.25) -> dict:
    touches = respected = broken = neutral = 0
    reach, brk = reaction_atr * atr, break_atr * atr
    lo, hi = zone["low"], zone["high"]
    i, n = 0, len(bars)
    while i < n:
        b = bars[i]
        if b["h"] < lo or b["l"] > hi:
            i += 1
            continue
        end = i
        while end + 1 < n and bars[end + 1]["h"] >= lo and bars[end + 1]["l"] <= hi:
            end += 1
        prev = bars[i - 1] if i > 0 else None
        below = prev["c"] < lo if prev else b["c"] < (lo + hi) / 2
        touches += 1
        outcome = "neutral"
        for k in range(i, min(n - 1, i + horizon) + 1):
            c = bars[k]
            through = c["c"] >= hi + brk if below else c["c"] <= lo - brk
            away = (c["c"] if k <= end else c["l"]) if below else (c["c"] if k <= end else c["h"])
            held = away <= lo - reach if below else away >= hi + reach
            if through:
                outcome = "broken"
                break
            if held:
                outcome = "respected"
                break
        if outcome == "respected":
            respected += 1
        elif outcome == "broken":
            broken += 1
        else:
            neutral += 1
        i = end + 1
    rate = (respected + 0.5 * neutral + 0.5) / (touches + 1)
    return {"touches": touches, "respected": respected, "broken": broken, "rate": _fixed(rate, 3)}


def _utc(t) -> dt.datetime:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc)


def _extremes(bars):
    high, low, close, open_, hi_i, lo_i, op_i = -INF, INF, None, None, -1, -1, -1
    for b in bars:
        if b["h"] > high:
            high, hi_i = b["h"], b["__i"]
        if b["l"] < low:
            low, lo_i = b["l"], b["__i"]
        close = b["c"]
        if open_ is None:
            open_, op_i = b["o"], b["__i"]
    return dict(high=high, low=low, open=open_, hi=hi_i, lo=lo_i, op=op_i) if high > low else None


def _aggregated(bars, bucket):
    out = []
    for b in bars:
        start = (b["t"] // bucket) * bucket
        if out and out[-1]["start"] == start:
            x = out[-1]
            x["h"], x["l"], x["c"], x["i"] = max(x["h"], b["h"]), min(x["l"], b["l"]), b["c"], b["__i"]
        else:
            out.append(dict(start=start, o=b["o"], h=b["h"], l=b["l"], c=b["c"], i=b["__i"]))
    return out


def _pivots(series, width=2):
    found = []
    for i in range(width, len(series) - width):
        around = series[i - width:i + width + 1]
        b = series[i]
        if b["h"] <= b["l"]:
            continue
        if all(x["h"] <= b["h"] for x in around):
            found.append(dict(price=b["h"], type="high", index=b["i"]))
        if all(x["l"] >= b["l"] for x in around):
            found.append(dict(price=b["l"], type="low", index=b["i"]))
    return found


def _profile(bars, step):
    bins: Dict[float, dict] = {}
    for b in bars[-96:]:
        v = b.get("volume") or 0
        price, volume = (b["h"] + b["l"] + b["c"]) / 3, v if v > 0 else 1
        key = _jround(price / step) * step
        e = bins.setdefault(key, {"volume": 0, "peak": 0, "index": b["__i"]})
        e["volume"] += volume
        if volume > e["peak"]:
            e["peak"], e["index"] = volume, b["__i"]
    if len(bins) < 5:
        return []
    ranked = sorted(bins.items(), key=lambda kv: -kv[1]["volume"])
    total = sum(e["volume"] for _, e in ranked)
    poc = ranked[0][0]
    order = sorted(bins)
    pi = order.index(poc)
    lo_i = hi_i = pi
    acc = bins[poc]["volume"]
    while acc < total * 0.7 and (lo_i > 0 or hi_i < len(order) - 1):
        below = bins[order[lo_i - 1]]["volume"] if lo_i > 0 else -1
        above = bins[order[hi_i + 1]]["volume"] if hi_i < len(order) - 1 else -1
        if above >= below:
            hi_i += 1
            acc += above
        else:
            lo_i -= 1
            acc += below
    return [dict(price=poc, label="Volume POC", source="volume", weight=0.7, index=bins[poc]["index"]),
            dict(price=order[hi_i], label="Value area high", source="volume", weight=0.55, index=bins[order[hi_i]]["index"]),
            dict(price=order[lo_i], label="Value area low", source="volume", weight=0.55, index=bins[order[lo_i]]["index"])]


def sources(bars, step, o) -> List[dict]:
    if len(bars) < 6:
        return []
    levels = []
    ix = [dict(b, __i=i) for i, b in enumerate(bars)]
    if len(ix) >= 20:
        days: Dict[str, list] = {}
        for b in ix:
            days.setdefault(_utc(b["t"]).strftime("%Y-%m-%d"), []).append(b)
        keys = sorted(days)
        if o["usePriorDay"]:
            for off, w in ((2, 0.9), (3, 0.5)):
                d = _extremes(days[keys[-off]]) if len(keys) >= off else None
                if not d:
                    continue
                tag = "Prior day" if off == 2 else "Two days ago"
                levels += [dict(price=d["high"], label=tag + " high", source="day", weight=w, index=d["hi"]),
                           dict(price=d["low"], label=tag + " low", source="day", weight=w, index=d["lo"])]
        today, yday = keys[-1], keys[-2] if len(keys) >= 2 else None
        if o["useSessions"]:
            for name, a, z in (("Asia", 0, 7), ("London", 7, 12), ("New York", 12, 17)):
                sb = [b for b in ix if _utc(b["t"]).strftime("%Y-%m-%d") in (today, yday) and a <= _utc(b["t"]).hour < z]
                s = _extremes(sb)
                if s:
                    levels += [dict(price=s["high"], label=name + " high", source="session", weight=0.6, index=s["hi"]),
                               dict(price=s["low"], label=name + " low", source="session", weight=0.6, index=s["lo"])]
        weeks: Dict[str, list] = {}
        for b in ix:
            d = _utc(b["t"]).date()
            weeks.setdefault((d - dt.timedelta(days=d.weekday())).isoformat(), []).append(b)
        wk = sorted(weeks)
        cur = _extremes(weeks[wk[-1]])
        if o["useWeek"] and cur and cur["open"] is not None:
            levels.append(dict(price=cur["open"], label="Weekly open", source="week", weight=0.5, index=cur["op"]))
        prev = _extremes(weeks[wk[-2]]) if len(wk) >= 2 else None
        if o["useWeek"] and prev:
            levels += [dict(price=prev["high"], label="Prior week high", source="week", weight=0.65, index=prev["hi"]),
                       dict(price=prev["low"], label="Prior week low", source="week", weight=0.65, index=prev["lo"])]
        if o["useHigherTf"]:
            for name, bucket in (("H4", 4 * HOUR), ("H1", HOUR)):
                series = _aggregated(ix, bucket)
                if len(series) < 12:
                    continue
                for p in _pivots(series, 2)[-6:]:
                    levels.append(dict(price=p["price"], label=f"{name} swing {p['type']}", source=name.lower(), weight=0.75, index=p["index"]))
    if o["useVolume"]:
        levels += _profile(ix, step)
    return [x for x in levels if x["price"] > 0]


def detect(bars: List[dict], step: float = 0.1, options: Optional[dict] = None) -> List[dict]:
    o = dict(DEFAULTS, **(options or {}))
    if o["minZones"] > o["maxZones"]:
        o["minZones"] = o["maxZones"]
    if len(bars) < 6:
        return []
    closed = bars[:-1]
    last = bars[-1]["c"]
    atr = _atr(closed, o["atrPeriod"])
    if not atr > 0:
        return []
    w = o["pivotWidth"]
    med = _median([_vol(b) for b in closed])
    piv = []
    for i in range(w, len(closed) - w):
        b = closed[i]
        if not b["h"] > b["l"]:
            continue
        around = closed[i - w:i] + closed[i + 1:i + 1 + w]
        after = closed[i + 1:i + 1 + o["reactionBars"]]
        rel = _vol(b) / med if med > 0 else 1
        if all(b["h"] >= x["h"] for x in around) and any(b["h"] > x["h"] for x in around):
            piv.append(dict(type="high", price=b["h"], index=i, reaction=(b["h"] - min((x["l"] for x in after), default=INF)) / atr, relVol=rel))
        if all(b["l"] <= x["l"] for x in around) and any(b["l"] < x["l"] for x in around):
            piv.append(dict(type="low", price=b["l"], index=i, reaction=(max((x["h"] for x in after), default=-INF) - b["l"]) / atr, relVol=rel))

    tol = o["clusterAtr"] * atr
    clusters = []
    for p in sorted(piv, key=lambda p: p["price"]):
        c = clusters[-1] if clusters else None
        if c and p["price"] - c["min"] <= tol:
            c["items"].append(p)
            c["max"] = p["price"]
        else:
            clusters.append(dict(items=[p], min=p["price"], max=p["price"]))

    pad = max(step, o["zoneWidthAtr"] * atr / 2)
    half = max(20, len(closed) / 3)
    rec = lambda idx: math.exp(-((len(closed) - 1 - idx) / half) * math.log(2))
    prox = lambda d: 1 / (1 + d / 6)
    cand = []
    for c in clusters:
        items = sorted(c["items"], key=lambda p: p["index"])
        latest = items[-1]
        low, high = c["min"] - pad, c["max"] + pad
        pos, cross, state = (-1 if latest["type"] == "high" else 1), 0, "UNTESTED"
        for i in range(latest["index"] + 1, len(closed)):
            b = closed[i]
            now = 1 if b["c"] > high else -1 if b["c"] < low else 0
            if now != 0 and now != pos:
                cross += 1
                pos = now
                continue
            if i > latest["index"] + w and b["h"] >= low and b["l"] <= high:
                state = "SWEPT" if (b["h"] > high if pos < 0 else b["l"] < low) else "TESTED"
        if cross == 1:
            state = "FLIPPED"
        if cross >= 2:
            continue
        mid = (c["min"] + c["max"]) / 2
        typ = "low" if last >= mid else "high"
        dist = abs(mid - last) / atr
        if dist > o["maxDistanceAtr"]:
            continue
        n = len(items)
        avg_r = sum(p["reaction"] if math.isfinite(p["reaction"]) else 0 for p in items) / n
        avg_v = sum(p["relVol"] for p in items) / n
        f = dict(touches=1 - math.exp(-n / 1.5), reaction=min(1, avg_r / 2), recency=rec(latest["index"]),
                 volume=min(1, avg_v / 2) if med > 0 else 0.5,
                 freshness={"UNTESTED": 1, "TESTED": 0.8, "FLIPPED": 0.75}.get(state, 0.65), proximity=prox(dist))
        highs = sum(1 for p in items if p["type"] == "high")
        lows = n - highs
        label = ("Role-flip level (highs + lows)" if highs and lows else
                 ("Repeated swing highs" if n > 1 else "Swing high") if highs else ("Repeated swing lows" if n > 1 else "Swing low"))
        cand.append(dict(low=low, high=high, mid=mid, type=typ, state=state, touches=n, f=f, dist=dist,
                         formed=latest["index"], label=label, ref=False))

    src = sources(closed, step, o)
    for z in cand:
        agreed = [s for s in src if abs(s["price"] - z["mid"]) <= max(pad, tol * 1.5)]
        z["f"]["confluence"] = min(1, len(agreed) / 2)
    for s in src:
        if any(abs(z["mid"] - s["price"]) < max(tol, pad * 2) for z in cand):
            continue
        dist = abs(s["price"] - last) / atr
        if dist > o["maxDistanceAtr"]:
            continue
        idx = s["index"] if isinstance(s.get("index"), int) else len(closed) - 1
        f = dict(touches=0.25, reaction=s["weight"], measured=0.5, confluence=0, recency=rec(idx),
                 volume=1 if s["source"] == "volume" else 0.5, freshness=1, proximity=prox(dist))
        cand.append(dict(low=s["price"] - pad, high=s["price"] + pad, mid=s["price"], type="high" if s["price"] > last else "low",
                         state="UNTESTED", touches=0, f=f, dist=dist, formed=idx, label=s["label"], ref=True))

    for z in cand:
        z["react"] = reactions(closed, z, atr)
        z["f"]["measured"] = z["react"]["rate"]
        z["score"] = _score(z["f"]) * (0.8 if z["ref"] else 1)

    gap = max(2 * tol, 0.5 * atr) + 2 * pad
    cand.sort(key=lambda z: (-z["score"], z["dist"]))
    i = len(cand) - 1
    while i >= 0:
        if any(abs(k["mid"] - cand[i]["mid"]) < gap for k in cand[:i]):
            cand.pop(i)
        i -= 1

    side_empty = lambda above: not any((z["mid"] > last) == above for z in cand)
    if len(cand) < o["minZones"] or side_empty(True) or side_empty(False):
        covered = lambda p: any(z["low"] - tol <= p <= z["high"] + tol for z in cand)
        extra = []
        for span in (10, 50, len(closed)):
            frm = max(0, len(closed) - span)
            hi, lo, hi_i, lo_i = -INF, INF, -1, -1
            for k in range(frm, len(closed)):
                if closed[k]["h"] > hi:
                    hi, hi_i = closed[k]["h"], k
                if closed[k]["l"] < lo:
                    lo, lo_i = closed[k]["l"], k
            tag = "Range" if span == len(closed) else f"{span}-bar"
            if hi > last + pad:
                extra.append(dict(price=hi, type="high", label=f"{tag} high", index=hi_i, weight=0.5))
            if lo < last - pad:
                extra.append(dict(price=lo, type="low", label=f"{tag} low", index=lo_i, weight=0.5))
        buckets: Dict[float, float] = {}
        for b in closed:
            k = _jround((b["h"] + b["l"] + b["c"]) / 3 / tol)
            buckets[k] = buckets.get(k, 0) + (_vol(b) or 1)
        if buckets:
            node = sorted(buckets.items(), key=lambda kv: -kv[1])[0]
            price = node[0] * tol
            if abs(price - last) > pad * 2:
                extra.append(dict(price=price, type="high" if price > last else "low", label="Volume node", index=len(closed) - 1, weight=0.6))
        raw = 4 * atr
        mag = 10 ** math.floor(math.log10(raw))
        rstep = next((m * mag for m in (1, 2, 5, 10) if m * mag >= raw), 10 * mag)
        for k in range(1, 4):
            extra.append(dict(price=(math.ceil(last / rstep) + k - 1) * rstep, type="high", label="Round number", index=len(closed) - 1, weight=0.35))
            extra.append(dict(price=(math.floor(last / rstep) - k + 1) * rstep, type="low", label="Round number", index=len(closed) - 1, weight=0.35))
        up = [e for e in extra if e["price"] > last]
        dn = [e for e in extra if e["price"] < last]
        order = []
        for k in range(max(len(up), len(dn))):
            if k < len(up):
                order.append(up[k])
            if k < len(dn):
                order.append(dn[k])
        for e in order:
            if len(cand) >= o["minZones"] and not side_empty(e["price"] > last):
                continue
            if abs(e["price"] - last) <= pad or covered(e["price"]) or any(abs(k["mid"] - e["price"]) < gap for k in cand):
                continue
            dist = abs(e["price"] - last) / atr
            if dist > o["maxDistanceAtr"]:
                continue
            f = dict(touches=0.3, reaction=e["weight"], confluence=0, recency=rec(e["index"]),
                     volume=1 if e["label"] == "Volume node" else 0.5, freshness=1, proximity=prox(dist))
            z = dict(low=e["price"] - pad, high=e["price"] + pad, mid=e["price"], type=e["type"], state="UNTESTED", touches=0,
                     f=f, dist=dist, formed=e["index"], label=e["label"], ref=True)
            z["react"] = reactions(closed, z, atr)
            z["f"]["measured"] = z["react"]["rate"]
            z["score"] = _score(z["f"]) * 0.8
            cand.append(z)

    ranked = sorted(cand, key=lambda z: (-z["score"], z["dist"]))
    picked = ranked[:o["maxZones"]]
    if o["maxZones"] >= 3:
        for above in (True, False):
            if any((z["mid"] > last) == above for z in picked):
                continue
            best = next((z for z in ranked if (z["mid"] > last) == above and z not in picked), None)
            if not best:
                continue
            count = lambda side: sum(1 for z in picked if (z["mid"] > last) == side)
            drop = -1
            for k in range(len(picked) - 1, -1, -1):
                if (picked[k]["mid"] > last) != above and count(not above) > 1:
                    drop = k
                    break
            if len(picked) < o["maxZones"]:
                picked.append(best)
            elif drop >= 0:
                picked[drop] = best
        picked.sort(key=lambda z: (-z["score"], z["dist"]))

    out = []
    for z in picked:
        state = z["state"]
        if z["low"] <= last <= z["high"]:
            state = "AT PRICE"
        elif state == "UNTESTED" and abs(z["mid"] - last) <= pad * 3:
            state = "NEAR PRICE"
        out.append(dict(side="buy" if z["type"] == "high" else "sell", low=_fixed(z["low"], 5), high=_fixed(z["high"], 5),
                        mid=z["mid"], strength=_fixed(min(0.98, max(0.05, z["score"])), 2), state=state, label=z["label"],
                        touches=z["touches"]))
    return out


# ---- glue for strategy files (studio.spec) -------------------------------------------------------

_INTS = ("minZones", "maxZones", "pivotWidth", "atrPeriod", "reactionBars")
_RANGES = dict(minZones=(1, 20), maxZones=(1, 20), pivotWidth=(1, 6), atrPeriod=(2, 200), reactionBars=(1, 50),
               clusterAtr=(0.05, 3), zoneWidthAtr=(0.02, 2), maxDistanceAtr=(1, 100))


def check(opts: dict) -> dict:
    """Zone settings from a strategy file, checked the way G3Po checks them."""
    o = dict(DEFAULTS)
    for k, v in (opts or {}).items():
        if k not in DEFAULTS:
            raise ValueError(f"unknown setting {k}")
        if isinstance(DEFAULTS[k], bool):
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false")
            o[k] = v
            continue
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ValueError(f"{k} must be a number")
        lo, hi = _RANGES[k]
        if k in _INTS:
            if float(v) != int(v):
                raise ValueError(f"{k} must be a whole number")
            v = int(v)
        if not lo <= v <= hi:
            raise ValueError(f"{k} must be between {lo} and {hi}")
        o[k] = v
    if o["minZones"] > o["maxZones"]:
        o["minZones"] = o["maxZones"]
    return o


def slot(now: dt.datetime, minutes: int) -> dt.datetime:
    """The refresh slot a minute falls in, counted from midnight so every run recomputes at the same times."""
    m = now.hour * 60 + now.minute
    return now.replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(minutes=m - m % minutes)


_NY = None
_CACHE: Dict[tuple, tuple] = {}


def _epoch(t: dt.datetime) -> int:
    global _NY
    if _NY is None:
        from zoneinfo import ZoneInfo
        _NY = ZoneInfo("America/New_York")
    return int(t.replace(tzinfo=_NY).timestamp())


def candles(bars, tf_min: int) -> List[dict]:
    """One-minute bars (New York time) grouped into tf_min candles on UTC boundaries, as MT5 draws them."""
    size, out = tf_min * 60, []
    for b in bars:
        t = _epoch(b.t)
        start = t - t % size
        if out and out[-1]["t"] == start:
            x = out[-1]
            x["h"], x["l"], x["c"] = max(x["h"], b.h), min(x["l"], b.l), b.c
        else:
            out.append(dict(t=start, o=b.o, h=b.h, l=b.l, c=b.c))
    return out


def for_bars(bars, tf_min: int, opts: dict):
    """(zones, ATR of the closed candles, last price) for the newest bars. Cached: the optimizer
    replays the same history many times and the zones do not depend on the strategy's other settings."""
    key = (bars[0].t, bars[-1].t, len(bars), tf_min, tuple(sorted(opts.items())))
    hit = _CACHE.get(key)
    if hit is None:
        cs = candles(bars, tf_min)
        zs = detect(cs, 0.1, opts) if len(cs) >= 6 else []
        hit = (zs, _atr(cs[:-1], opts["atrPeriod"]) if len(cs) > 2 else 0.0, cs[-1]["c"] if cs else 0.0)
        if len(_CACHE) > 300_000:
            _CACHE.clear()
        _CACHE[key] = hit
    return hit
