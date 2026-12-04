"""Parameter search for one strategy file: a genetic algorithm (GA), alone or inside walk-forward (WFA).

GA: a population of parameter sets; each generation keeps the best (elite), breeds the rest by
tournament selection, uniform crossover and mutation on the parameter grid. Each set is scored by a
full backtest with the same engine the trader uses. Identical sets are scored once.

WFA: the history is cut into rolling windows of `train` years followed by `test` years. The GA picks
parameters on each train window only; they are then run, untouched, on the test window that follows.
The test windows chained together are the out-of-sample (OOS) result: the honest estimate.

    python -m aegis_lab.studio.optimize --file s.json --bars m1.parquet \\
        --param target.r:1:4:0.5 --param stop.value:2:10:1 --mode wfa --train 3 --test 1 --json out.json
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import pathlib
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from typing import Dict, List, Optional, Tuple

from ..live.engine import RiskLimits
from .backtest import load_bars, run
from .spec import compile_spec

OBJECTIVES = ("sharpe", "return", "calmar", "pf")


# ------------------------------------------------------------------------------ parameters
def parse_param(text: str) -> dict:
    """'target.r:1:4:0.5' -> {path, lo, hi, step}."""
    parts = text.split(":")
    if len(parts) != 4:
        raise ValueError(f"параметр '{text}': нужно путь:от:до:шаг")
    path, lo, hi, step = parts[0].strip(), float(parts[1]), float(parts[2]), float(parts[3])
    if not path or step <= 0 or hi < lo:
        raise ValueError(f"параметр '{text}': неверный диапазон")
    return {"path": path, "lo": lo, "hi": hi, "step": step}


def grid(p: dict) -> List[float]:
    n = int(math.floor((p["hi"] - p["lo"]) / p["step"] + 1e-9)) + 1
    return [round(p["lo"] + i * p["step"], 6) for i in range(n)]


def apply(spec: dict, params: List[dict], values: Tuple[float, ...]) -> dict:
    s = copy.deepcopy(spec)
    for p, v in zip(params, values):
        node = s
        keys = p["path"].split(".")
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        node[keys[-1]] = int(v) if float(v).is_integer() and p["step"] >= 1 else v
    return s


# ------------------------------------------------------------------------------- scoring
def score(res: dict, objective: str, min_trades: int) -> float:
    if res.get("trades", 0) < min_trades:
        return -1e9
    def val(key, missing):
        v = res.get(key)
        return missing if v is None else v

    if objective == "return":
        return val("cagr_pct", 0.0)
    if objective == "calmar":
        return val("cagr_pct", 0.0) / max(val("max_dd_pct", 0.0), 1.0)
    if objective == "pf":
        return val("profit_factor", 0.0)
    return val("sharpe", -1e9)


_BARS: list = []
_CFG: dict = {}


def _init(bars, cfg):
    global _BARS, _CFG
    _BARS, _CFG = bars, cfg


def _slice(start: dt.date, end: dt.date) -> list:
    return [b for b in _BARS if start <= b.t.date() < end]


def _evaluate(job) -> Tuple[Tuple[float, ...], dict]:
    values, start, end = job
    spec = apply(_CFG["spec"], _CFG["params"], values)
    try:
        sleeve = compile_spec(spec)
    except Exception as e:  # a parameter set the strategy rules reject scores lowest
        return values, {"error": str(e), "trades": 0}
    bars = _slice(start, end)
    if not bars:
        return values, {"trades": 0}
    c = _CFG
    r = run([sleeve], bars, c["equity"], c["cost"], c["slip"], 0.3, RiskLimits(max_dd_pct=c["max_dd"], daily_loss_pct=c["daily_loss"]),
            None, c["swap_long"], c["swap_short"], snippets=0)
    keep = ("trades", "return_pct", "cagr_pct", "max_dd_pct", "sharpe", "profit_factor", "win_rate_pct", "end_equity", "start_equity")
    return values, {**{k: r.get(k) for k in keep}, "curve": r.get("curve", [])}


class Pool:
    """Process pool when there is more than one CPU, plain loop otherwise (and in tests)."""

    def __init__(self, bars, cfg, workers: int):
        self.ex = ProcessPoolExecutor(workers, initializer=_init, initargs=(bars, cfg)) if workers > 1 else None
        if not self.ex:
            _init(bars, cfg)

    def map(self, jobs):
        return list(self.ex.map(_evaluate, jobs)) if self.ex else [_evaluate(j) for j in jobs]

    def close(self):
        if self.ex:
            self.ex.shutdown()


# ------------------------------------------------------------------------------------- GA
def ga(pool: Pool, params: List[dict], start, end, objective, min_trades, pop=16, gens=8, elite=2,
       mutation=0.2, seed=1, progress=None, done=0.0, share=1.0) -> List[dict]:
    """Returns every scored set, best first: [{values, score, result}]."""
    rnd = random.Random(seed)
    grids = [grid(p) for p in params]
    space = 1
    for g in grids:
        space *= len(g)
    pop = max(2, min(pop, space))
    seen: Dict[Tuple[float, ...], dict] = {}

    def rand_one():
        return tuple(rnd.choice(g) for g in grids)

    people = list({rand_one() for _ in range(pop * 3)})[:pop]
    while len(people) < pop:
        people.append(rand_one())
    for gen in range(gens):
        todo = [v for v in dict.fromkeys(people) if v not in seen]
        for v, res in pool.map([(v, start, end) for v in todo]):
            seen[v] = {"values": list(v), "score": score(res, objective, min_trades), "result": res}
        if progress:
            progress(done + share * (gen + 1) / gens)
        ranked = sorted(dict.fromkeys(people), key=lambda v: seen[v]["score"], reverse=True)
        if len(seen) >= space or gen == gens - 1:
            break

        def pick():
            a, b = rnd.sample(ranked, 2) if len(ranked) > 1 else (ranked[0], ranked[0])
            return a if seen[a]["score"] >= seen[b]["score"] else b

        nxt = ranked[:elite]
        while len(nxt) < pop:
            a, b = pick(), pick()
            child = [x if rnd.random() < 0.5 else y for x, y in zip(a, b)]
            for i, g in enumerate(grids):
                if rnd.random() < mutation:
                    j = g.index(child[i]) + rnd.choice((-1, 1)) * rnd.randint(1, max(1, len(g) // 4))
                    child[i] = g[max(0, min(len(g) - 1, j))]
            child = tuple(child)
            # a set already scored adds nothing: try a fresh one instead, so the search keeps exploring
            for _ in range(20):
                if child not in seen and child not in nxt:
                    break
                child = rand_one()
            nxt.append(child)
        people = nxt
    return sorted(seen.values(), key=lambda r: r["score"], reverse=True)


# ------------------------------------------------------------------------------------ WFA
def add_years(d: dt.date, years: float) -> dt.date:
    """Calendar months, so windows start on the same day of the month every time."""
    m = d.month - 1 + round(years * 12)
    y, m = d.year + m // 12, m % 12 + 1
    for day in (d.day, 28):
        try:
            return dt.date(y, m, day)
        except ValueError:
            continue
    return dt.date(y, m, 28)


def windows(first: dt.date, last: dt.date, train: float, test: float) -> List[Tuple[dt.date, dt.date, dt.date]]:
    """[(train_start, test_start, test_end)], the test windows back to back up to `last`."""
    out, s = [], first
    while True:
        ts = add_years(s, train)
        if ts >= last:
            break
        te = min(add_years(ts, test), last)
        out.append((s, ts, te))
        if te >= last:
            break
        s = add_years(s, test)
    return out


def chain(curves: List[List], start_equity: float) -> List[List]:
    """Join the test equity curves by their % changes, so the OOS result compounds."""
    out, e = [], start_equity
    for c in curves:
        if not c:
            continue
        base = c[0][1] or 1
        prev = None
        for day, v in c:
            prev = e * v / base
            out.append([day, round(prev, 2)])
        e = prev
    return out


def oos_stats(curve: List[List], start_equity: float) -> dict:
    if len(curve) < 2:
        return {}
    end = curve[-1][1]
    days = (dt.date.fromisoformat(curve[-1][0]) - dt.date.fromisoformat(curve[0][0])).days or 1
    peak, mdd = start_equity, 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = max(mdd, 1 - v / peak)
    rets = [curve[i][1] / curve[i - 1][1] - 1 for i in range(1, len(curve)) if curve[i - 1][1]]
    m = sum(rets) / len(rets)
    sd = (sum((x - m) ** 2 for x in rets) / max(1, len(rets) - 1)) ** 0.5
    return {"return_pct": round((end / start_equity - 1) * 100, 2),
            "cagr_pct": round(((end / start_equity) ** (365.25 / days) - 1) * 100, 2),
            "max_dd_pct": round(mdd * 100, 2), "sharpe": round(m / sd * 365 ** 0.5, 2) if sd else None}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", required=True, help="strategy file to tune")
    ap.add_argument("--bars", required=True)
    ap.add_argument("--server-offset", type=int, default=7)
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--param", action="append", default=[], help="path:from:to:step, repeatable")
    ap.add_argument("--mode", choices=("ga", "wfa"), default="wfa")
    ap.add_argument("--objective", choices=OBJECTIVES, default="sharpe")
    ap.add_argument("--min-trades", type=int, default=30)
    ap.add_argument("--pop", type=int, default=16)
    ap.add_argument("--gens", type=int, default=8)
    ap.add_argument("--elite", type=int, default=2)
    ap.add_argument("--mutation", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--train", type=float, default=3.0, help="WFA: years to pick parameters on")
    ap.add_argument("--test", type=float, default=1.0, help="WFA: years to check them on")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--equity", type=float, default=10_000)
    ap.add_argument("--cost", type=float, default=0.12)
    ap.add_argument("--slip", type=float, default=0.03)
    ap.add_argument("--swap-long", type=float, default=0.0)
    ap.add_argument("--swap-short", type=float, default=0.0)
    ap.add_argument("--max-dd", type=float, default=25)
    ap.add_argument("--daily-loss", type=float, default=3)
    ap.add_argument("--json")
    ap.add_argument("--progress", action="store_true")
    a = ap.parse_args(argv)

    def fail(msg):
        print(json.dumps({"error": msg}, ensure_ascii=False))
        return 2

    try:
        params = [parse_param(p) for p in a.param]
        spec = json.loads(pathlib.Path(a.file).read_text(encoding="utf-8"))
        compile_spec(spec)
    except Exception as e:
        return fail(str(e))
    if not params:
        return fail("Добавьте хотя бы один параметр для подбора.")
    bars = load_bars(a.bars, a.start, a.end, a.server_offset)
    if not bars:
        return fail("В выбранном периоде нет свечей.")
    prog = (lambda f: print(f"progress {min(1.0, f):.3f}", file=sys.stderr, flush=True)) if a.progress else None
    cfg = {"spec": spec, "params": params, "equity": a.equity, "cost": a.cost, "slip": a.slip, "swap_long": a.swap_long,
           "swap_short": a.swap_short, "max_dd": a.max_dd, "daily_loss": a.daily_loss}
    first, last = bars[0].t.date(), bars[-1].t.date() + dt.timedelta(days=1)
    gakw = dict(pop=a.pop, gens=a.gens, elite=a.elite, mutation=a.mutation, seed=a.seed, progress=prog)
    out = {"mode": a.mode, "strategy": spec.get("name"), "objective": a.objective, "params": params,
           "from": first.isoformat(), "to": (last - dt.timedelta(days=1)).isoformat(), "start_equity": a.equity,
           "ga": {k: getattr(a, k) for k in ("pop", "gens", "elite", "mutation", "seed")}}
    pool = Pool(bars, cfg, a.workers)
    try:
        if a.mode == "ga":
            ranked = ga(pool, params, first, last, a.objective, a.min_trades, **gakw)
            out["top"] = [{"values": r["values"], "score": round(r["score"], 4),
                           **{k: v for k, v in r["result"].items() if k != "curve"}} for r in ranked[:20]]
            out["evaluated"] = len(ranked)
            if ranked:
                out["best_curve"] = ranked[0]["result"].get("curve", [])
        else:
            wins = windows(first, last, a.train, a.test)
            if not wins:
                return fail(f"Истории мало: нужно больше {a.train:g} лет на подбор плюс проверка.")
            out["train_years"], out["test_years"] = a.train, a.test
            rows, curves = [], []
            for k, (s, ts, te) in enumerate(wins):
                ranked = ga(pool, params, s, ts, a.objective, a.min_trades, done=k / len(wins), share=1 / len(wins),
                            **{**gakw, "seed": a.seed + k})
                best = ranked[0]
                _, test = pool.map([(tuple(best["values"]), ts, te)])[0]
                curves.append(test.get("curve", []))
                rows.append({"train": [s.isoformat(), ts.isoformat()], "test": [ts.isoformat(), te.isoformat()],
                             "values": best["values"], "train_score": round(best["score"], 4),
                             "train_cagr_pct": best["result"].get("cagr_pct"), "evaluated": len(ranked),
                             "test_result": {k2: v for k2, v in test.items() if k2 != "curve"}})
            out["windows"] = rows
            out["oos_curve"] = chain(curves, a.equity)
            out["oos"] = oos_stats(out["oos_curve"], a.equity)
            tr = [r["train_cagr_pct"] for r in rows if r["train_cagr_pct"] is not None]
            te_ = [r["test_result"].get("cagr_pct") for r in rows if r["test_result"].get("cagr_pct") is not None]
            if tr and te_ and sum(tr):
                # walk-forward efficiency: how much of the in-sample yearly return survived out of sample
                out["efficiency_pct"] = round(sum(te_) / len(te_) / (sum(tr) / len(tr)) * 100, 1)
            out["test_positive"] = f"{sum(1 for v in te_ if v > 0)}/{len(te_)}"
    finally:
        pool.close()
    text = json.dumps(out, ensure_ascii=False)
    if a.json:
        pathlib.Path(a.json).write_text(text, encoding="utf-8")
        print(json.dumps({k: v for k, v in out.items() if k not in ("oos_curve", "best_curve", "top", "windows")}, ensure_ascii=False))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
