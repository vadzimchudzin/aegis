"""Trader + risk manager.

The trader turns sleeve intents into orders and manages open positions (OCO cancel, stop and
target from the real fill, break-even). The risk manager has the last word: it can shrink, block
or flatten, and its halts survive a restart through the state file.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import pathlib
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from .broker import OZ_PER_LOT, Broker
from .sleeves import Intent, Sleeve, SleeveState, session_of


@dataclass
class RiskLimits:
    daily_loss_pct: float = 3.0  # flatten and stop for the rest of the session
    max_dd_pct: float = 25.0  # from peak equity: flatten and stop until a person resets
    # before that, smaller size: (drawdown %, size multiplier), checked from the deepest
    dd_ladder: tuple = ((10.0, 0.5), (15.0, 0.25))
    max_spread: float = 1.5  # $/oz: no new entries while the spread is wider
    max_lots: float = 5.0  # all open and pending volume together
    asia_stop_pct: float = 2.0  # disaster stop on the stopless Asia position
    max_risk_pct: float = 1.0  # any one trade


@dataclass
class RiskState:
    peak: float = 0.0
    day: Optional[str] = None
    day_start: float = 0.0
    halted: str = ""  # "" | "day" | "dd"


class RiskManager:
    def __init__(self, limits: RiskLimits, state: RiskState):
        self.lim, self.st = limits, state

    def update(self, now: dt.datetime, equity: float) -> Optional[str]:
        """Returns a reason to flatten everything, or None."""
        day = session_of(now).isoformat()
        if self.st.day != day:
            self.st.day, self.st.day_start = day, equity
            if self.st.halted == "day":
                self.st.halted = ""
        self.st.peak = max(self.st.peak, equity)
        if self.st.halted:
            return None
        if equity < self.st.day_start * (1 - self.lim.daily_loss_pct / 100):
            self.st.halted = "day"
            return f"daily loss over {self.lim.daily_loss_pct}%"
        if equity < self.st.peak * (1 - self.lim.max_dd_pct / 100):
            self.st.halted = "dd"
            return f"drawdown over {self.lim.max_dd_pct}% from peak {self.st.peak:.0f}"
        return None

    def entry_block(self, spread: float) -> Optional[str]:
        if self.st.halted:
            return f"halted ({self.st.halted})"
        if spread > self.lim.max_spread:
            return f"spread {spread:.2f} > {self.lim.max_spread}"
        return None

    def size_mult(self, equity: float) -> float:
        dd = (1 - equity / self.st.peak) * 100 if self.st.peak else 0.0
        m = 1.0
        for level, mult in sorted(self.lim.dd_ladder):
            if dd >= level:
                m = mult
        return m

    def cap_lots(self, lots: float, open_lots: float) -> float:
        return max(0.0, min(lots, self.lim.max_lots - open_lots))


@dataclass
class Book:
    """What the trader remembers per sleeve between minutes (persisted)."""
    pending: Dict[str, List[int]] = field(default_factory=dict)
    plan: Dict[str, dict] = field(default_factory=dict)  # target_r, be_r, cap_pct, risk per sleeve
    managed: Dict[str, int] = field(default_factory=dict)  # position id -> fill fixed (1)


class Trader:
    def __init__(self, broker: Broker, sleeves: List[Sleeve], risk: RiskManager,
                 state_path: Optional[pathlib.Path] = None, log=print):
        self.b, self.sleeves, self.risk, self.path, self.log = broker, sleeves, risk, state_path, log
        self.book = Book()
        self.events: List[str] = []
        self._load()

    # ---------------------------------------------------------------- persistence
    def _load(self):
        if not self.path or not self.path.exists():
            return
        d = json.loads(self.path.read_text())
        self.risk.st = RiskState(**d.get("risk", {}))
        bk = d.get("book", {})
        self.book = Book(bk.get("pending", {}), bk.get("plan", {}), bk.get("managed", {}))
        for s in self.sleeves:
            st = d.get("sleeves", {}).get(s.name)
            if st:
                st["session"] = dt.date.fromisoformat(st["session"]) if st.get("session") else None
                s.state = SleeveState(**st)

    def save(self):
        if not self.path:
            return
        sl = {}
        for s in self.sleeves:
            x = asdict(s.state)
            x["session"] = x["session"].isoformat() if x["session"] else None
            sl[s.name] = x
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"risk": asdict(self.risk.st), "book": asdict(self.book), "sleeves": sl}))
        tmp.replace(self.path)

    def _say(self, now, msg):
        line = f"{now:%Y-%m-%d %H:%M} NY  {msg}"
        self.events.append(line)
        self.log(line)

    # ---------------------------------------------------------------- one minute
    def step(self, now: dt.datetime, bars) -> None:
        eq = self.b.equity()
        why = self.risk.update(now, eq)
        if why:
            self._say(now, f"RISK: {why}. Flattening everything.")
            self.flatten(now)
        self._manage(now)
        price = self.b.price()
        session = session_of(now)
        for s in self.sleeves:
            st = s.state
            if st.session and st.session != session and st.placed and not st.closed:
                # the session ended before the sleeve's exit time (early close, holiday, outage)
                st.closed = True
                self._apply(now, Intent("close", s.name, reason="session ended before exit time"))
        for s in self.sleeves:
            for it in s.step(now, bars, price):
                self._apply(now, it)
        self.save()

    def flatten(self, now):
        for o in self.b.orders():
            self.b.cancel(o.id)
        for p in self.b.positions():
            self.b.close(p.id)
        self.book.pending.clear()

    def _open_lots(self) -> float:
        return sum(p.lots for p in self.b.positions()) + sum(o.lots for o in self.b.orders())

    def _lots(self, x: float) -> float:
        step = self.b.lot_step()
        return math.floor(x / step + 1e-9) * step

    def _apply(self, now, it: Intent):
        if it.kind == "cancel":
            for o in self.b.orders():
                if o.sleeve == it.sleeve:
                    self.b.cancel(o.id)
                    self._say(now, f"{it.sleeve}: cancel unfilled order ({it.reason})")
            self.book.pending.pop(it.sleeve, None)
            return
        if it.kind == "close":
            for o in self.b.orders():
                if o.sleeve == it.sleeve:
                    self.b.cancel(o.id)
            for p in self.b.positions():
                if p.sleeve == it.sleeve:
                    self.b.close(p.id)
                    self._say(now, f"{it.sleeve}: close {'long' if p.side > 0 else 'short'} ({it.reason})")
            self.book.pending.pop(it.sleeve, None)
            return
        block = self.risk.entry_block(self.b.spread())
        if block:
            self._say(now, f"{it.sleeve}: skip entry, {block}")
            return
        eq = self.b.equity()
        mult = self.risk.size_mult(eq)
        if mult < 1:
            self._say(now, f"{it.sleeve}: size x{mult} (drawdown ladder)")
        if it.kind == "market":
            px = self.b.price()
            lots = self._lots(self.risk.cap_lots(mult * it.notional_x * eq / (px * OZ_PER_LOT), self._open_lots()))
            if lots <= 0:
                return
            sl = px * (1 - it.side * self.risk.lim.asia_stop_pct / 100)
            if self.b.market(it.sleeve, it.side, lots, sl):
                self._say(now, f"{it.sleeve}: {'buy' if it.side > 0 else 'sell'} {lots:.2f} lots at ~{px:.2f} ({it.reason})")
            return
        # OCO stop pair, sized on the wider leg so neither side risks more than risk_pct
        r_long = it.hi - it.stop_long
        r_short = it.stop_short - it.lo
        if it.cap_pct:
            r_long = min(r_long, it.cap_pct / 100 * it.hi)
            r_short = min(r_short, it.cap_pct / 100 * it.lo)
        risk_oz = max(r_long, r_short)
        if risk_oz <= 0:
            return
        pct = min(it.risk_pct, self.risk.lim.max_risk_pct)
        want = mult * pct / 100 * eq / (risk_oz * OZ_PER_LOT)
        lots = self._lots(self.risk.cap_lots(want, self._open_lots()) / 1.0)
        if lots <= 0:
            self._say(now, f"{it.sleeve}: size below one lot step, skipped")
            return
        ids = []
        a = self.b.buy_stop(it.sleeve, it.hi, lots, it.hi - r_long, it.hi + it.target_r * r_long)
        c = self.b.sell_stop(it.sleeve, it.lo, lots, it.lo + r_short, it.lo - it.target_r * r_short)
        ids = [x for x in (a, c) if x]
        self.book.pending[it.sleeve] = ids
        self.book.plan[it.sleeve] = {"target_r": it.target_r, "be_r": it.be_r, "cap_pct": it.cap_pct,
                                     "stop_long": it.stop_long, "stop_short": it.stop_short}
        self._say(now, f"{it.sleeve}: OCO {lots:.2f} lots, buy {it.hi:.2f} / sell {it.lo:.2f} ({it.reason})")

    def _manage(self, now):
        """OCO cancel, stop/target from the real fill, break-even."""
        pos = self.b.positions()
        live_ids = {o.id for o in self.b.orders()}
        for sleeve, ids in list(self.book.pending.items()):
            if any(p.sleeve == sleeve for p in pos):
                for oid in ids:
                    if oid in live_ids:
                        self.b.cancel(oid)
                self.book.pending.pop(sleeve)
        last = self.b.bars(1)
        for p in pos:
            plan = self.book.plan.get(p.sleeve)
            if not plan:
                continue
            key = str(p.id)
            stop0 = plan["stop_long"] if p.side == 1 else plan["stop_short"]
            if key not in self.book.managed:
                risk = abs(p.entry - stop0)
                if plan.get("cap_pct") and risk > plan["cap_pct"] / 100 * p.entry:
                    risk = plan["cap_pct"] / 100 * p.entry
                sl = p.entry - p.side * risk
                tp = p.entry + p.side * plan["target_r"] * risk
                self.b.modify(p.id, sl, tp)
                self.book.managed[key] = risk
                self._say(now, f"{p.sleeve}: filled {'long' if p.side > 0 else 'short'} {p.lots:.2f} at {p.entry:.2f}, stop {sl:.2f}, target {tp:.2f}")
                continue
            be = plan.get("be_r") or 0
            risk = self.book.managed[key]
            if be and last and (p.side * (p.sl - p.entry) < 0):
                best = last[-1].h if p.side == 1 else last[-1].l
                if p.side * (best - p.entry) >= be * risk:
                    self.b.modify(p.id, p.entry, p.tp)
                    self._say(now, f"{p.sleeve}: stop to break-even at {p.entry:.2f}")
        live = {str(p.id) for p in pos}
        self.book.managed = {k: v for k, v in self.book.managed.items() if k in live}

    # ---------------------------------------------------------------- report
    def report(self, now) -> str:
        eq = self.b.equity()
        st = self.risk.st
        pos = self.b.positions()
        lines = [f"Aegis {now:%Y-%m-%d %H:%M} NY. Equity {eq:,.2f}, today "
                 f"{(eq / st.day_start - 1) * 100 if st.day_start else 0:+.2f}%, from peak "
                 f"{(eq / st.peak - 1) * 100 if st.peak else 0:+.2f}%."
                 + (f" HALTED ({st.halted})." if st.halted else "")]
        for p in pos:
            lines.append(f"open: {p.sleeve} {'long' if p.side > 0 else 'short'} {p.lots:.2f} at {p.entry:.2f}, stop {p.sl:.2f}")
        lines += self.events[-20:]
        self.events.clear()
        return "\n".join(lines)
