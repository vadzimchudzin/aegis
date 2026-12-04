"""Chart feed for the AEGIS app: candles, quote and account from the MT5 terminal, no trading.

    aegis-trader.exe feed --out aegis-chart.json --request aegis-chart-req.json

Runs next to the autotrader and keeps running when trading is off, so the chart and the account
card always work. It reads the wanted timeframe from the request file (written by the app) and
writes a snapshot every two seconds. Times are New York wall time written as UTC seconds, the same
clock as the trader's marks, so the app can put decisions on the candles without conversions.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import sys
import time

TIMEFRAMES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
MAX_BARS = 3000


def read_request(path: pathlib.Path | None) -> dict:
    want = {"tf": "M5", "count": 600}
    if path and path.exists():
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if d.get("tf") in TIMEFRAMES:
                want["tf"] = d["tf"]
            if isinstance(d.get("count"), int):
                want["count"] = max(50, min(MAX_BARS, d["count"]))
            want["footprint"] = bool(d.get("footprint"))
        except (OSError, ValueError):
            pass
    return want


def tf_const(mt5, name: str):
    return getattr(mt5, f"TIMEFRAME_{name}")


def account_card(mt5, acc) -> dict:
    hedging = getattr(mt5, "ACCOUNT_MARGIN_MODE_RETAIL_HEDGING", 2)
    demo = getattr(mt5, "ACCOUNT_TRADE_MODE_DEMO", 0)
    return {
        "login": int(acc.login), "server": acc.server, "name": getattr(acc, "name", ""),
        "company": getattr(acc, "company", ""), "currency": acc.currency,
        "balance": float(acc.balance), "equity": float(acc.equity),
        "margin_free": float(getattr(acc, "margin_free", 0.0)), "leverage": int(getattr(acc, "leverage", 0)),
        "demo": int(getattr(acc, "trade_mode", 0)) == demo,
        "hedging": int(getattr(acc, "margin_mode", hedging)) == hedging,
    }


def snapshot(mt5, symbol: str, offset_h: int, want: dict) -> dict:
    acc = mt5.account_info()
    if acc is None:
        return {"ok": False, "problem": f"MT5 не вошёл в счёт: {mt5.last_error()}"}
    out = {"ok": True, "account": account_card(mt5, acc), "symbol": symbol, "tf": want["tf"]}
    if not mt5.symbol_select(symbol, True):
        out.update(ok=False, problem=f"{symbol} нет на этом счёте")
        return out
    off = offset_h * 3600
    tick = mt5.symbol_info_tick(symbol)
    if tick is not None:
        out["tick"] = {"t": int(tick.time) - off, "bid": float(tick.bid), "ask": float(tick.ask)}
    rates = mt5.copy_rates_from_pos(symbol, tf_const(mt5, want["tf"]), 0, want["count"])
    out["bars"] = [[int(r["time"]) - off, float(r["open"]), float(r["high"]), float(r["low"]),
                    float(r["close"]), int(r["tick_volume"])] for r in (rates if rates is not None else [])]
    if want.get("footprint"):
        try:
            out["fp"] = tick_footprint(mt5, symbol, off, [b[0] for b in out["bars"]], TF_SECONDS.get(want["tf"], 300))
        except Exception as e:  # a broker without tick history still gets candles
            out["fp_problem"] = f"Тики недоступны: {e!r}"
    return out


TF_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
FP_BARS = 80          # footprint for the last bars only: ticks are heavy
FP_MAX_SECONDS = 2 * 86400


def footprint(ticks, bar_times, tf_seconds: int, step: float) -> dict:
    """Ticks -> per-bar price levels with buy and sell volume, delta and cumulative delta.

    MT5 CFD gold has no exchange volume, so each tick is classed by the tick rule on the bid: a rise
    is a buy, a fall a sell, no change keeps the last side. Volume is the tick's own volume when the
    broker sends one, otherwise 1 per tick. `ticks` is a sequence of (t, bid, volume) in NY seconds.
    """
    index = {t: i for i, t in enumerate(bar_times)}
    rows: dict = {}
    last, side = None, 1
    for t, bid, vol in ticks:
        if last is not None:
            if bid > last:
                side = 1
            elif bid < last:
                side = -1
        last = bid
        bt = int(t) - int(t) % tf_seconds
        if bt not in index:
            continue
        lvl = round(round(bid / step) * step, 2)
        bar = rows.setdefault(bt, {})
        cell = bar.setdefault(lvl, [0, 0])
        cell[0 if side > 0 else 1] += vol or 1
    out, cum = [], 0
    for bt in sorted(rows):
        levels = sorted(([p, b, s] for p, (b, s) in rows[bt].items()), key=lambda x: x[0])
        buy = sum(x[1] for x in levels)
        sell = sum(x[2] for x in levels)
        cum += buy - sell
        poc = max(levels, key=lambda x: x[1] + x[2])[0] if levels else None
        out.append({"t": bt, "buy": buy, "sell": sell, "delta": buy - sell, "cum": cum, "poc": poc, "levels": levels})
    return {"step": step, "bars": out}


def fp_step(tf_seconds: int) -> float:
    return 0.1 if tf_seconds <= 60 else 0.25 if tf_seconds <= 300 else 0.5 if tf_seconds <= 1800 else 1.0


def tick_footprint(mt5, symbol: str, off: int, bar_times, tf_seconds: int) -> dict | None:
    if not bar_times or tf_seconds > 3600:
        return None
    times = bar_times[-FP_BARS:]
    start = max(times[0], times[-1] + tf_seconds - FP_MAX_SECONDS)
    frm = dt.datetime.fromtimestamp(start + off, dt.timezone.utc)
    to = dt.datetime.fromtimestamp(times[-1] + tf_seconds + off + 60, dt.timezone.utc)
    raw = mt5.copy_ticks_range(symbol, frm, to, mt5.COPY_TICKS_ALL)
    if raw is None or len(raw) == 0:
        return None
    names = raw.dtype.names or ()
    vol = "volume_real" if "volume_real" in names else ("volume" if "volume" in names else None)
    ticks = ((int(r["time"]) - off, float(r["bid"]), float(r[vol]) if vol else 0.0) for r in raw if float(r["bid"]) > 0)
    return footprint(ticks, [t for t in times if t >= start - start % tf_seconds], tf_seconds, fp_step(tf_seconds))


def write(path: pathlib.Path, data: dict) -> None:
    data["written"] = dt.datetime.now(dt.timezone.utc).isoformat()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def run(mt5, out: pathlib.Path, request: pathlib.Path | None, symbol: str, offset_h: int, login=None,
        password=None, server=None, terminal=None, every: float = 2.0, rounds: int | None = None) -> None:
    kw = {k: v for k, v in (("path", terminal), ("login", login), ("password", password), ("server", server)) if v}
    up, n = False, 0
    while rounds is None or n < rounds:
        n += 1
        if not up:
            up = bool(mt5.initialize(**kw))
            if not up:
                write(out, {"ok": False, "problem": f"Терминал MT5 не отвечает: {mt5.last_error()}"})
                time.sleep(min(30.0, every * 5))
                continue
        try:
            write(out, snapshot(mt5, symbol, offset_h, read_request(request)))
        except Exception as e:  # the terminal went away mid-read: reconnect next round
            write(out, {"ok": False, "problem": f"Связь с MT5 потеряна: {e!r}"})
            mt5.shutdown()
            up = False
        time.sleep(every)


def main(argv=None) -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="aegis-trader feed")
    ap.add_argument("--out", required=True)
    ap.add_argument("--request")
    ap.add_argument("--symbol", default="XAUUSD")
    ap.add_argument("--server-offset", type=int, default=7)
    ap.add_argument("--login", type=int)
    ap.add_argument("--server")
    ap.add_argument("--path", help="terminal64.exe of the MT5 terminal to attach to")
    a = ap.parse_args(argv)
    import MetaTrader5 as mt5

    run(mt5, pathlib.Path(a.out), pathlib.Path(a.request) if a.request else None, a.symbol, a.server_offset,
        a.login, os.environ.get("AEGIS_MT5_PASSWORD"), a.server, a.path)


if __name__ == "__main__":
    main()
