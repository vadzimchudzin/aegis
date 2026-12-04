"""Strategy files: a whole strategy written as plain JSON, compiled to a live Sleeve.

The same file drives the live trader and the backtest, so a strategy tested here trades the
same way on the account. Times are New York wall time "HH:MM"; a session runs 17:00 -> 17:00
and is named by the date it ends on (see live.sleeves).

A file looks like this (every field is described in FIELDS below):

    {
      "name": "london_30m",
      "sizing": {"risk_pct": 0.25},
      "days": ["mon", "tue", "wed", "thu", "fri"],
      "entry": {"type": "range_breakout", "range": {"from": "03:00", "to": "03:30"},
                "direction": "both", "buffer_pct": 0.0},
      "stop": {"type": "range_opposite"},
      "target": {"r": 2.0},
      "cancel_entries_at": "12:00",
      "exit_at": "16:00"
    }

Three entry types cover the five validated sleeves and most session setups traders use:

* range_breakout: high/low of the bars in a time range, stop orders above and below.
* volatility_breakout: open at a time +/- k x the previous session's range (Williams).
* market: buy or sell at a time.
* zone: G3Po liquidity zones (studio.zones, the same algorithm as the G3Po app). Bounce: enter when
  a bar touches a zone and closes on its side; sweep: enter when price closes beyond a zone and
  then back inside it (a false break). Zones are recomputed every refresh_min from the last 3000
  one-minute bars, grouped into tf_min candles.
"""

from __future__ import annotations

import datetime as dt
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..live.sleeves import Bar, Intent, Sleeve, at, session_of
from . import zones

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# field -> (meaning, default). Kept here so the app editor and the docs read one list.
FIELDS: Dict[str, tuple] = {
    "name": ("unique id, letters/digits/_; also the order comment and magic number seed", None),
    "enabled": ("false keeps the file but never trades it", True),
    "sizing.risk_pct": ("% of equity lost if the stop is hit (stop-based entries)", None),
    "sizing.notional_x": ("position value as a multiple of equity (market entries without a stop)", None),
    "days": ("session days to trade, by the date the session ends on", DAYS[:5]),
    "entry.type": ("range_breakout | volatility_breakout | market", None),
    "entry.range.from / to": ("range window, NY time; bars that start inside it count", None),
    "entry.range.skip_bars": ("ignore the first N bars of the range (e.g. the opening spike)", 0),
    "entry.range.min_bars_pct": ("skip the day if fewer bars than this % of the window arrived", 60),
    "entry.min_range_usd / max_range_usd": ("skip the day if the range is outside these $/oz", None),
    "entry.buffer_pct": ("place the stop orders this % of price beyond the range", 0.0),
    "entry.direction": ("both | long | short", "both"),
    "entry.place_within_min": ("orders must go out within N minutes of the range end", 5),
    "entry.at": ("time of a market or volatility_breakout entry", None),
    "entry.window_min": ("how late after `at` the entry may still go out", 10),
    "entry.k": ("volatility_breakout: distance = k x previous session range", 0.5),
    "entry.min_prev_bars": ("volatility_breakout: previous session needs this many bars", 300),
    "entry.side": ("market: long | short", "long"),
    "entry.mode": ("zone: bounce | sweep", "bounce"),
    "entry.from / to": ("zone: the window entries may happen in, NY time", None),
    "entry.min_strength": ("zone: trade only zones with G3Po strength >= this (0..1)", 0.5),
    "entry.tf_min": ("zone: candle size the zones are built on, minutes (5 | 15 | 30 | 60)", 15),
    "entry.refresh_min": ("zone: recompute zones this often, minutes", 60),
    "entry.sweep_min": ("zone sweep: price must close back inside within N minutes", 30),
    "entry.max_trades": ("zone: entries per session at most", 2),
    "entry.cooldown_min": ("zone: minutes to wait after an entry before the next", 60),
    "entry.zones.*": ("zone: G3Po zone settings (pivotWidth, clusterAtr, zoneWidthAtr, maxZones, ...)", None),
    "stop.buffer_atr": ("zone stop: put the stop this many ATR (of tf_min candles) beyond the zone", 0.5),
    "stop.type": ("range_opposite | entry_open | zone | usd | pct | atr | none", "range_opposite"),
    "stop.value": ("usd: $/oz; pct: % of price; atr: multiple of ATR", None),
    "stop.atr_bars": ("atr: number of 1-minute bars in the ATR", 60),
    "stop.cap_pct": ("never risk more than this % of price per oz, whatever the stop says", None),
    "target.r": ("take profit at this multiple of the risk; 0 = none, exit by time", 2.0),
    "breakeven_r": ("move the stop to entry once price has gone this many R in favour", 0),
    "cancel_entries_at": ("unfilled orders are cancelled at this time", None),
    "exit_at": ("any open position is closed at this time", None),
}


class SpecError(ValueError):
    pass


def _hhmm(s: Any, what: str) -> int:
    if isinstance(s, int):
        v = s
    else:
        try:
            h, m = str(s).split(":")
            v = int(h) * 100 + int(m)
        except Exception:
            raise SpecError(f"{what}: time must look like \"HH:MM\", got {s!r}")
    if not (0 <= v // 100 < 24 and 0 <= v % 100 < 60):
        raise SpecError(f"{what}: {s!r} is not a time of day")
    return v


def _mins(a: int, b: int) -> int:
    m = (b // 100 * 60 + b % 100) - (a // 100 * 60 + a % 100)
    return m if m > 0 else m + 1440


def _num(d: dict, key: str, what: str, default=None, lo=None, hi=None):
    v = d.get(key, default)
    if v is None:
        return None
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        raise SpecError(f"{what}.{key}: must be a number, got {v!r}")
    if lo is not None and v < lo or hi is not None and v > hi:
        raise SpecError(f"{what}.{key}: {v} is outside {lo}..{hi}")
    return float(v)


@dataclass
class Spec:
    raw: dict
    name: str
    enabled: bool
    risk_pct: float
    notional_x: float
    weekdays: tuple
    entry: str
    r0: int = 0
    r1: int = 0
    skip_bars: int = 0
    min_bars_pct: float = 60.0
    min_range: Optional[float] = None
    max_range: Optional[float] = None
    buffer_pct: float = 0.0
    direction: str = "both"
    place_within: int = 5
    t_at: int = 0
    window: int = 10
    k: float = 0.5
    min_prev_bars: int = 300
    side: int = 1
    stop: str = "range_opposite"
    stop_value: float = 0.0
    atr_bars: int = 60
    cap_pct: Optional[float] = None
    target_r: float = 2.0
    be_r: float = 0.0
    cancel_at: Optional[int] = None
    exit_at: Optional[int] = None
    mode: str = "bounce"
    min_strength: float = 0.5
    tf_min: int = 15
    refresh_min: int = 60
    sweep_min: int = 30
    max_trades: int = 2
    cooldown_min: int = 60
    zone_opts: Optional[dict] = None
    buffer_atr: float = 0.5


def parse(d: dict) -> Spec:
    """Check a strategy dict and return a Spec, or raise SpecError naming the bad field."""
    if not isinstance(d, dict):
        raise SpecError("a strategy is a JSON object")
    name = d.get("name")
    if not isinstance(name, str) or not name or not all(c.isalnum() or c == "_" for c in name):
        raise SpecError("name: letters, digits and _ only")
    sz = d.get("sizing") or {}
    risk = _num(sz, "risk_pct", "sizing", lo=0, hi=5) or 0.0
    notional = _num(sz, "notional_x", "sizing", lo=0, hi=10) or 0.0
    days = d.get("days", DAYS[:5])
    if not isinstance(days, list) or not days or any(x not in DAYS for x in days):
        raise SpecError(f"days: a list from {DAYS}")
    e = d.get("entry") or {}
    et = e.get("type")
    if et not in ("range_breakout", "volatility_breakout", "market", "zone"):
        raise SpecError("entry.type: range_breakout | volatility_breakout | market | zone")
    st = d.get("stop") or {}
    s = Spec(raw=d, name=name, enabled=bool(d.get("enabled", True)), risk_pct=risk, notional_x=notional,
             weekdays=tuple(DAYS.index(x) for x in days), entry=et)
    s.stop = st.get("type", "range_opposite" if et == "range_breakout" else
                    "entry_open" if et == "volatility_breakout" else "zone" if et == "zone" else "none")
    if s.stop not in ("range_opposite", "entry_open", "zone", "usd", "pct", "atr", "none"):
        raise SpecError("stop.type: range_opposite | entry_open | zone | usd | pct | atr | none")
    if s.stop == "zone" and et != "zone":
        raise SpecError("stop.type zone only works with a zone entry")
    if s.stop == "range_opposite" and et != "range_breakout":
        raise SpecError("stop.type range_opposite only works with a range_breakout entry")
    if s.stop == "entry_open" and et != "volatility_breakout":
        raise SpecError("stop.type entry_open only works with a volatility_breakout entry")
    if s.stop in ("usd", "pct", "atr"):
        s.stop_value = _num(st, "value", "stop", lo=1e-9)
        if s.stop_value is None:
            raise SpecError(f"stop.value is needed for stop.type {s.stop}")
        s.atr_bars = int(_num(st, "atr_bars", "stop", 60, lo=2, hi=1440))
    if s.stop == "zone":
        s.buffer_atr = _num(st, "buffer_atr", "stop", 0.5, lo=0, hi=10)
    s.cap_pct = _num(st, "cap_pct", "stop", lo=1e-6, hi=20)
    tg = d.get("target") or {}
    s.target_r = _num(tg, "r", "target", 2.0, lo=0, hi=1000)
    if s.target_r == 0:
        s.target_r = 100.0  # no target: the position ends at the stop or by time
    s.be_r = _num(d, "breakeven_r", "", 0.0, lo=0, hi=100) or 0.0
    s.cancel_at = _hhmm(d["cancel_entries_at"], "cancel_entries_at") if d.get("cancel_entries_at") else None
    s.exit_at = _hhmm(d["exit_at"], "exit_at") if d.get("exit_at") else None
    if s.exit_at is None:
        raise SpecError("exit_at: every strategy needs a time to close (no position stays overnight by accident)")

    if et == "range_breakout":
        r = e.get("range") or {}
        s.r0, s.r1 = _hhmm(r.get("from"), "entry.range.from"), _hhmm(r.get("to"), "entry.range.to")
        s.skip_bars = int(_num(r, "skip_bars", "entry.range", 0, lo=0, hi=1000))
        s.min_bars_pct = _num(r, "min_bars_pct", "entry.range", 60, lo=0, hi=100)
        if s.skip_bars >= _mins(s.r0, s.r1):
            raise SpecError("entry.range.skip_bars leaves no bars in the range")
        s.min_range = _num(e, "min_range_usd", "entry", lo=0)
        s.max_range = _num(e, "max_range_usd", "entry", lo=0)
        s.buffer_pct = _num(e, "buffer_pct", "entry", 0.0, lo=0, hi=5)
        s.direction = e.get("direction", "both")
        if s.direction not in ("both", "long", "short"):
            raise SpecError("entry.direction: both | long | short")
        s.place_within = int(_num(e, "place_within_min", "entry", 5, lo=1, hi=1440))
        if s.cancel_at is None:
            s.cancel_at = s.exit_at
    elif et == "zone":
        s.mode = e.get("mode", "bounce")
        if s.mode not in ("bounce", "sweep"):
            raise SpecError("entry.mode: bounce | sweep")
        s.r0, s.r1 = _hhmm(e.get("from"), "entry.from"), _hhmm(e.get("to"), "entry.to")
        s.min_strength = _num(e, "min_strength", "entry", 0.5, lo=0, hi=1)
        s.tf_min = int(_num(e, "tf_min", "entry", 15))
        if s.tf_min not in (5, 15, 30, 60):
            raise SpecError("entry.tf_min: 5 | 15 | 30 | 60")
        s.refresh_min = int(_num(e, "refresh_min", "entry", 60, lo=1, hi=1440))
        s.sweep_min = int(_num(e, "sweep_min", "entry", 30, lo=1, hi=600))
        s.max_trades = int(_num(e, "max_trades", "entry", 2, lo=1, hi=20))
        s.cooldown_min = int(_num(e, "cooldown_min", "entry", 60, lo=0, hi=1440))
        s.direction = e.get("direction", "both")
        if s.direction not in ("both", "long", "short"):
            raise SpecError("entry.direction: both | long | short")
        zo = e.get("zones") or {}
        if not isinstance(zo, dict) or any(k not in zones.DEFAULTS for k in zo):
            raise SpecError(f"entry.zones: keys from {sorted(zones.DEFAULTS)}")
        try:
            s.zone_opts = zones.check(zo)
        except ValueError as x:
            raise SpecError(f"entry.zones: {x}")
    else:
        s.t_at = _hhmm(e.get("at"), "entry.at")
        s.window = int(_num(e, "window_min", "entry", 10, lo=1, hi=1440))
        if et == "volatility_breakout":
            s.k = _num(e, "k", "entry", 0.5, lo=0.01, hi=10)
            s.min_prev_bars = int(_num(e, "min_prev_bars", "entry", 300, lo=0, hi=1440))
            s.direction = e.get("direction", "both")
            if s.direction not in ("both", "long", "short"):
                raise SpecError("entry.direction: both | long | short")
        else:
            side = e.get("side", "long")
            if side not in ("long", "short"):
                raise SpecError("entry.side: long | short")
            s.side = 1 if side == "long" else -1
    if s.stop == "none":
        if et != "market":
            raise SpecError("stop.type none only works with a market entry (sized by notional_x)")
        if not notional:
            raise SpecError("sizing.notional_x is needed for a market entry without a stop")
    elif not risk:
        raise SpecError("sizing.risk_pct is needed when the strategy has a stop")
    return s


def _atr(bars: List[Bar], n: int) -> float:
    b = bars[-n - 1:]
    if len(b) < 2:
        return 0.0
    tr = [max(x.h, p.c) - min(x.l, p.c) for p, x in zip(b, b[1:])]
    return sum(tr) / len(tr)


@dataclass
class SpecSleeve(Sleeve):
    """A Sleeve that does what a strategy file says."""

    spec: Spec = None  # type: ignore[assignment]
    _skip_day: dict = field(default_factory=dict)
    _z: dict = field(default_factory=dict)

    def _stop_dist(self, bars, price) -> float:
        s = self.spec
        if s.stop == "usd":
            return s.stop_value
        if s.stop == "pct":
            return s.stop_value / 100 * price
        if s.stop == "atr":
            return s.stop_value * _atr(bars, s.atr_bars)
        return 0.0

    def step(self, now, bars, price):
        s = self.spec
        sess = session_of(now)
        self.reset(sess)
        tx = at(sess, s.exit_at)
        if now >= tx:
            return self._close()
        if s.entry == "range_breakout":
            return self._range(now, sess, bars, price)
        if s.entry == "zone":
            return self._zone(now, sess, bars, price)
        return self._timed(now, sess, bars, price)

    def _zone(self, now, sess, bars, price):
        s, z = self.spec, self._z
        if z.get("session") != sess:
            z.clear()
            z.update(session=sess, used=set(), trades=0, last_entry=None, pending={}, key=None, zones=[], atr=0.0)
        t0, t1 = at(sess, s.r0), at(sess, s.r1)
        if not (t0 <= now < t1) or sess.weekday() not in s.weekdays or not bars:
            return []
        if z["trades"] >= s.max_trades:
            return []
        if z["last_entry"] is not None and now - z["last_entry"] < dt.timedelta(minutes=s.cooldown_min):
            return []
        key = zones.slot(now, s.refresh_min)
        if key != z["key"]:
            z["key"] = key
            z["zones"], z["atr"], ref = zones.for_bars(bars, s.tf_min, s.zone_opts)
            z["zones"] = [dict(q, below=q["high"] < ref, id=round(q["mid"] * 2) / 2) for q in z["zones"]
                          if q["strength"] >= s.min_strength and (q["high"] < ref or q["low"] > ref)]
        b, A = bars[-1], z["atr"]
        if A <= 0:
            return []
        buf = s.buffer_atr * A
        for q in z["zones"]:
            if q["id"] in z["used"]:
                continue
            long_ = q["below"]
            if (s.direction == "long" and not long_) or (s.direction == "short" and long_):
                continue
            side = 1 if long_ else -1
            if s.mode == "bounce":
                touched = b.l <= q["high"] if long_ else b.h >= q["low"]
                if not touched:
                    continue
                z["used"].add(q["id"])
                held = b.c >= q["low"] if long_ else b.c <= q["high"]
                if not held:
                    continue
                stop = q["low"] - buf if long_ else q["high"] + buf
                why = f"bounce {q['low']:.2f}-{q['high']:.2f} s{q['strength']:.2f}"
            else:
                p = z["pending"].get(q["id"])
                beyond = b.c < q["low"] if long_ else b.c > q["high"]
                if p is None:
                    if beyond:
                        z["pending"][q["id"]] = {"since": b.t, "ext": b.l if long_ else b.h}
                    continue
                p["ext"] = min(p["ext"], b.l) if long_ else max(p["ext"], b.h)
                back = b.c > q["low"] if long_ else b.c < q["high"]
                if not back:
                    if b.t - p["since"] >= dt.timedelta(minutes=s.sweep_min):
                        z["used"].add(q["id"])
                    continue
                z["used"].add(q["id"])
                stop = p["ext"] - buf if long_ else p["ext"] + buf
                why = f"sweep {q['low']:.2f}-{q['high']:.2f} to {p['ext']:.2f} s{q['strength']:.2f}"
            if side * (price - stop) <= 0:
                continue
            if s.stop in ("usd", "pct", "atr"):
                d = self._stop_dist(bars, price)
                stop = price - side * d
            z["trades"] += 1
            z["last_entry"] = now
            self.state.placed = True
            self.state.closed = False
            return [Intent("market", self.name, side=side, risk_pct=s.risk_pct, stop_long=stop, stop_short=stop,
                           target_r=s.target_r, be_r=s.be_r, cap_pct=s.cap_pct, reason=why)]
        return []

    def _range(self, now, sess, bars, price):
        s = self.spec
        out: List[Intent] = []
        t1, tw = at(sess, s.r1), at(sess, s.cancel_at)
        if now >= tw and self.state.placed and not self.state.cancelled:
            self.state.cancelled = True
            out.append(Intent("cancel", self.name, reason="entry window over"))
        if self.state.done or self.state.placed or not (t1 <= now < min(t1 + dt.timedelta(minutes=s.place_within), tw)):
            return out
        self.state.done = True
        if sess.weekday() not in s.weekdays:
            return out
        t0 = at(sess, s.r0)
        rb = [b for b in bars if t0 <= b.t < t1]
        if s.skip_bars:
            t0s = t0 + dt.timedelta(minutes=s.skip_bars)
            rb = [b for b in rb if b.t >= t0s]
        if len(rb) < s.min_bars_pct / 100 * (_mins(s.r0, s.r1) - s.skip_bars):
            return [Intent("cancel", self.name, reason="range has too few bars")]
        hi, lo = max(b.h for b in rb), min(b.l for b in rb)
        if hi <= lo:
            return out
        width = hi - lo
        if s.min_range is not None and width < s.min_range or s.max_range is not None and width > s.max_range:
            return out + [Intent("cancel", self.name, reason=f"range {width:.2f} outside the filter")]
        buf = s.buffer_pct / 100 * price
        up, dn = hi + buf, lo - buf
        if s.stop == "range_opposite":
            sl_long, sl_short = dn, up
        else:
            d = self._stop_dist(bars, price)
            if d <= 0:
                return out
            sl_long, sl_short = up - d, dn + d
        self.state.placed = True
        out.append(Intent("oco", self.name,
                          hi=up if s.direction in ("both", "long") else 0.0,
                          lo=dn if s.direction in ("both", "short") else 0.0,
                          risk_pct=s.risk_pct, stop_long=sl_long, stop_short=sl_short,
                          target_r=s.target_r, be_r=s.be_r, cap_pct=s.cap_pct,
                          reason=f"range {lo:.2f}-{hi:.2f}"))
        return out

    def _timed(self, now, sess, bars, price):
        s = self.spec
        out: List[Intent] = []
        if s.cancel_at is not None and now >= at(sess, s.cancel_at) and self.state.placed and not self.state.cancelled:
            self.state.cancelled = True
            out.append(Intent("cancel", self.name, reason="entry window over"))
        ta = at(sess, s.t_at)
        if self.state.done or not (ta <= now < ta + dt.timedelta(minutes=s.window)):
            return out
        self.state.done = True
        if sess.weekday() not in s.weekdays:
            return out
        if s.entry == "market":
            self.state.placed = True
            if s.stop == "none":
                return out + [Intent("market", self.name, side=s.side, notional_x=s.notional_x,
                                     reason="timed entry")]
            d = self._stop_dist(bars, price)
            if d <= 0:
                self.state.placed = False
                return out
            return out + [Intent("market", self.name, side=s.side, risk_pct=s.risk_pct,
                                 stop_long=price - d, stop_short=price + d, target_r=s.target_r,
                                 be_r=s.be_r, cap_pct=s.cap_pct, reason="timed entry")]
        # volatility breakout around the open
        before = [b for b in bars if session_of(b.t) < sess]
        prev = session_of(before[-1].t) if before else None
        pb = [b for b in before if session_of(b.t) == prev]
        if len(pb) < s.min_prev_bars:
            return out
        rng = max(b.h for b in pb) - min(b.l for b in pb)
        if rng <= 0:
            return out
        dist = s.k * rng
        up, dn = price + dist, price - dist
        if s.stop == "entry_open":
            sl_long = sl_short = price
        else:
            d = self._stop_dist(bars, price)
            if d <= 0:
                return out
            sl_long, sl_short = up - d, dn + d
        self.state.placed = True
        return out + [Intent("oco", self.name,
                             hi=up if s.direction in ("both", "long") else 0.0,
                             lo=dn if s.direction in ("both", "short") else 0.0,
                             risk_pct=s.risk_pct, stop_long=sl_long, stop_short=sl_short,
                             target_r=s.target_r, be_r=s.be_r, cap_pct=s.cap_pct,
                             reason=f"open {price:.2f} +/- {dist:.2f}")]


def compile_spec(d: dict, scale: float = 1.0) -> SpecSleeve:
    s = parse(d)
    weight = s.risk_pct if s.stop != "none" else s.notional_x
    sl = SpecSleeve(s.name, weight * scale, spec=s)
    if s.stop != "none":
        s.risk_pct *= scale
    else:
        s.notional_x *= scale
    return sl


def load_dir(path, scale: float = 1.0) -> List[SpecSleeve]:
    """Every enabled *.json strategy in a folder, sorted by name. Names must be unique."""
    out, seen = [], set()
    for p in sorted(pathlib.Path(path).glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise SpecError(f"{p.name}: not valid JSON ({e})")
        try:
            sl = compile_spec(d, scale)
        except SpecError as e:
            raise SpecError(f"{p.name}: {e}")
        if sl.name in seen:
            raise SpecError(f"{p.name}: name {sl.name!r} is used twice")
        seen.add(sl.name)
        if sl.spec.enabled:
            out.append(sl)
    return out
