"""Run the autonomous trader.

Demo / live (Windows with the MetaTrader 5 terminal installed and logged in, or pass the login):
    python -m aegis_lab.live --broker mt5 --login 123 --password ... --server RoboForex-Demo

Replay on history with simulated fills (CSV or parquet of New York 1-minute bars t,o,h,l,c):
    python -m aegis_lab.live --broker paper --replay bars.parquet --start 2026-01-01

Environment: AEGIS_REPORT_WEBHOOK, if set, receives the daily report as JSON {"text": ...}.
"""

from __future__ import annotations

import sys
import argparse
import datetime as dt
import json
import os
import pathlib
import time
import urllib.request
from typing import Optional

from .broker import MT5Broker, PaperBroker
from .guard import AccountLock, AccountMismatch, restart_terminal, same_account, should_restart, terminal_exe
from .engine import friday_close, load_news, Control, RiskLimits, RiskManager, RiskState, Trader, parse_quiet
from .sleeves import Bar, portfolio


def _sleeves(a):
    if not getattr(a, "strategies", None):
        return portfolio(a.scale)
    from ..studio.spec import load_dir
    from .broker import register

    sl = load_dir(a.strategies, a.scale)
    if not sl:
        raise SystemExit(f"no enabled strategies in {a.strategies}")
    register([s.name for s in sl])
    return sl

NY = None


def ny_now() -> dt.datetime:
    from zoneinfo import ZoneInfo

    return dt.datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None, second=0, microsecond=0)


def post_report(text: str) -> None:
    url = os.environ.get("AEGIS_REPORT_WEBHOOK")
    print(text, flush=True)
    if not url:
        return
    try:
        req = urllib.request.Request(url, json.dumps({"text": text}).encode(),
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10).read()
    except Exception as e:  # a report must never stop trading
        print(f"report webhook failed: {e}", flush=True)


def read_control(path: pathlib.Path, trader: Trader) -> None:
    """The app writes {"paused": bool, "flatten": bool, "reset_halt": bool, "stop": bool, "seq": n}.
    One-shot commands are applied once per new seq. `stop` ends the process after the current
    minute; open trades stay on the account with their stops and are picked up on the next start."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    c = trader.control
    c.paused = bool(d.get("paused", False))
    if "quiet" in d:  # the app can change quiet hours without a restart
        try:
            fc = friday_close(d["friday_close"]) if "friday_close" in d else getattr(trader, "_friday", [])
            trader._friday = fc
            c.quiet = parse_quiet(d.get("quiet") or "") + fc
        except ValueError as e:
            print("WARNING:", e, flush=True)
    seq = d.get("seq")
    if seq is not None and seq != getattr(trader, "_seq", None):
        trader._seq = seq
        c.flatten = c.flatten or bool(d.get("flatten"))
        c.reset_halt = c.reset_halt or bool(d.get("reset_halt"))
        if d.get("stop"):
            trader.stop_requested = True


def write_status(path: pathlib.Path, trader: Trader, extra: dict, account_block: Optional[str] = None) -> None:
    if account_block:
        d = {"error": account_block, "paused": True}
    else:
        try:
            d = trader.status()
        except Exception as e:  # the terminal went away mid-read
            d = {"error": repr(e)}
    d.update(extra, written=dt.datetime.now(dt.timezone.utc).isoformat())
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, default=str), encoding="utf-8")
    tmp.replace(path)


def load_bars(path: str):
    import pandas as pd

    p = pathlib.Path(path)
    df = pd.read_parquet(p) if p.suffix == ".parquet" else pd.read_csv(p, index_col=0, parse_dates=True)
    df = df.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c"})
    return [Bar(t.to_pydatetime(), o, h, l, c) for t, o, h, l, c in
            zip(df.index, df.o.to_numpy(), df.h.to_numpy(), df.l.to_numpy(), df.c.to_numpy())]


def replay(trader: Trader, broker: PaperBroker, bars, report_every_day=False):
    for b in bars:
        broker.set_price(b.o)
        trader.step(b.t, broker.bars(3000))
        broker.feed(b)
        if report_every_day and b.t.hour == 17 and b.t.minute == 5:
            print(trader.report(b.t))
    return broker


def configure_trader(tr: Trader, a: argparse.Namespace) -> None:
    tr._friday = friday_close(a.friday_close)
    tr.control.quiet = parse_quiet(a.quiet) + tr._friday
    if a.journal:
        from .audit import Journal
        tr.journal = Journal(a.journal)
    if a.news:
        tr.control.news = load_news(a.news)
        tr.control.news_before = tr.control.news_after = a.news_minutes
        print(f"news filter: {len(tr.control.news)} events, ±{a.news_minutes} min", flush=True)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252; logs carry Cyrillic and emoji
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker", choices=["mt5", "paper"], default="paper")
    ap.add_argument("--replay")
    ap.add_argument("--start")
    ap.add_argument("--equity", type=float, default=10_000)
    ap.add_argument("--scale", type=float, default=1.0, help="multiplies every sleeve's size")
    ap.add_argument("--state", default=str(pathlib.Path.home() / "aegis-live-state.json"))
    ap.add_argument("--login", type=int, help="only to check the open terminal is on this account")
    ap.add_argument("--password", default=os.environ.get("AEGIS_MT5_PASSWORD"))
    ap.add_argument("--server")
    ap.add_argument("--quiet", default="", help="New York hours with no trading, e.g. '22:00-02:00,12:30-13:00'")
    ap.add_argument("--friday-close", default="", help="New York time on Friday to close everything before the weekend, e.g. 16:30")
    ap.add_argument("--path", help="terminal64.exe of the MT5 terminal to attach to")
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--server-offset", type=int, default=7, help="broker server time minus New York")
    ap.add_argument("--daily-loss", type=float, default=3.0)
    ap.add_argument("--max-dd", type=float, default=25.0)
    ap.add_argument("--max-spread", type=float, default=1.5)
    ap.add_argument("--max-lots", type=float, default=5.0)
    ap.add_argument("--weekly-loss", type=float, default=0.0, help="%%, 0 = off")
    ap.add_argument("--monthly-loss", type=float, default=0.0, help="%%, 0 = off")
    ap.add_argument("--news", help="calendar.csv: no entries around NFP, CPI and FOMC")
    ap.add_argument("--news-minutes", type=int, default=15, help="minutes before and after an event")
    ap.add_argument("--status", help="write a status JSON here every minute (for the app)")
    ap.add_argument("--control", help="read pause / flatten / reset commands from this JSON")
    ap.add_argument("--strategies", help="folder of strategy files (default: the five built-in sleeves)")
    ap.add_argument("--shadow", help="folder of candidate strategies to forward-test on live bars, no orders")
    ap.add_argument("--journal", help="hash-chained decision journal (JSONL), for audit and export")
    ap.add_argument("--allow-real", action="store_true", help="trade on a real (non-demo) account")
    a = ap.parse_args()
    lim = RiskLimits(daily_loss_pct=a.daily_loss, max_dd_pct=a.max_dd, max_spread=a.max_spread,
                     max_lots=a.max_lots, weekly_loss_pct=a.weekly_loss, monthly_loss_pct=a.monthly_loss)

    if a.broker == "paper":
        if not a.replay:
            raise SystemExit("paper broker needs --replay")
        bars = load_bars(a.replay)
        if a.start:
            bars = [b for b in bars if b.t >= dt.datetime.fromisoformat(a.start)]
        br = PaperBroker(a.equity)
        tr = Trader(br, _sleeves(a), RiskManager(lim, RiskState()), None, log=lambda s: None)
        configure_trader(tr, a)
        replay(tr, br, bars, report_every_day=False)
        by = {}
        for c in br.closed:
            by.setdefault(c["sleeve"], []).append(c["pnl"])
        for k, v in sorted(by.items()):
            print(f"{k:14s} trades {len(v):4d}  pnl {sum(v):+10.2f}  win {sum(x > 0 for x in v) / len(v):.0%}")
        print(f"equity {a.equity:,.0f} -> {br.equity():,.2f}")
        return

    try:  # Windows has no time-zone database; without it every session time would be wrong
        ny_now()
    except Exception as e:
        raise SystemExit(f"New York time zone unavailable ({e!r}): pip install tzdata")
    import MetaTrader5 as mt5

    kw = {k: v for k, v in (("login", a.login), ("password", a.password), ("server", a.server), ("path", a.path)) if v}
    if not mt5.initialize(**kw):
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    acc = mt5.account_info()
    if acc is None or not getattr(acc, "login", 0):
        raise SystemExit("MT5 открыт, но не вошёл в счёт: войдите в счёт в самом терминале MT5")
    if a.login and int(acc.login) != a.login:
        raise SystemExit(f"в терминале открыт счёт #{acc.login}, а ожидался #{a.login}")
    demo = int(getattr(acc, "trade_mode", 0)) == getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
    if not demo and not a.allow_real:
        raise SystemExit(f"account #{acc.login} on {acc.server} is not a demo account; "
                         f"pass --allow-real to trade it")
    # One trader per account, across every AEGIS install on this machine.
    import tempfile
    lock = AccountLock(os.environ.get("AEGIS_LOCK_DIR") or tempfile.gettempdir(), int(acc.login))
    lock.acquire()
    import atexit
    atexit.register(lock.release)
    br = MT5Broker(mt5, a.symbol, a.server_offset)
    tr = Trader(br, _sleeves(a), RiskManager(lim, RiskState()), pathlib.Path(a.state))
    configure_trader(tr, a)
    status = pathlib.Path(a.status) if a.status else None
    control = pathlib.Path(a.control) if a.control else None
    extra = {"account": int(acc.login), "server": acc.server, "demo": demo, "scale": a.scale,
             "currency": acc.currency, "pid": os.getpid(), "problems": []}
    account_block = None

    def require_original_account() -> None:
        nonlocal account_block
        if not account_block:
            problem = same_account(mt5, acc.login, acc.server)
            if problem:
                account_block = f"{problem}. Проверьте счёт в MT5 и перезапустите автотрейдер."
                extra["problems"].append(account_block)
                post_report(f"Aegis: {account_block}")
        if account_block:
            raise AccountMismatch(account_block)

    br.before_send = require_original_account
    shadow = None
    if a.shadow:
        from .shadow import Shadow

        shadow = Shadow(a.shadow, br.equity(), log=lambda s: print(s, flush=True))
    clock = br.check_clock()
    if clock:
        extra["problems"].append(clock)
        print("WARNING:", clock, flush=True)
    post_report(f"Aegis trader started on {acc.server} #{acc.login} ({'demo' if demo else 'REAL'}), "
                f"equity {br.equity():,.2f}, scale {a.scale}.")
    exe = a.path or terminal_exe(mt5.terminal_info())
    last, last_status, fails = None, None, 0
    while True:
        now = ny_now()
        if control:
            read_control(control, tr)
        if now != last and not account_block:
            last = now
            try:
                terminal = mt5.terminal_info()
                if not terminal or not getattr(terminal, "connected", True):
                    raise ConnectionError("terminal not connected to the broker")
                require_original_account()
                bars = br.bars(3000)
                tr.step(now, bars)
                fails = 0
                if shadow:
                    try:
                        shadow.step(now, bars)
                        extra["shadow"] = shadow.status()
                    except Exception as e:  # the forward test must never stop trading
                        print(f"{now} shadow failed: {e!r}", flush=True)
                extra["problems"] = [p for p in extra["problems"] if not p.startswith("step")]
                if now.hour == 17 and now.minute == 5:
                    post_report(tr.report(now))
            except AccountMismatch:
                pass  # only a person restarting the trader clears the account block
            except Exception as e:
                fails += 1
                msg = f"step failed {fails}x: {e!r}"
                print(f"{now} {msg}", flush=True)
                extra["problems"] = [p for p in extra["problems"] if not p.startswith("step")] + [msg]
                if fails in (3, 30, 300):
                    post_report(f"Aegis: {msg}. Reconnecting to MT5.")
                mt5.shutdown()
                if should_restart(fails):
                    post_report(f"Aegis: MT5 does not answer for {fails} min, restarting the terminal.")
                    restart_terminal(exe, log=lambda s: print(s, flush=True))
                    time.sleep(20)
                time.sleep(min(30, 2 * fails))
                if mt5.initialize(**kw):
                    try:
                        require_original_account()
                    except AccountMismatch:
                        pass
        if status and now != last_status:
            write_status(status, tr, extra, account_block)
            last_status = now
        if getattr(tr, "stop_requested", False):
            tr.save()
            if shadow:
                shadow.save()
            extra["stopped"] = True
            if status:
                write_status(status, tr, extra, account_block)
            post_report("Aegis trader stopped by a person. Open trades keep their stops.")
            mt5.shutdown()
            return
        time.sleep(1.0)


if __name__ == "__main__":
    main()
