"""Memory review: turns the trade memory into conclusions and proposed strategy edits.

    findings   per strategy, the slices of live trades (session weekday, side, entry hour, exit
               reason) that lose clearly while the rest of the strategy does better
    proposals  edits a person can check: drop a losing weekday, keep only the side that earns.
               Each edit is a full strategy file that passes the same schema check, with the risk
               size untouched. A model, when connected, may add up to two more and writes the
               conclusions in plain words; it never picks a winner and never predicts prices.
    check      when a history file is set, each proposal is backtested against the current file
               over the whole history (a quick look, not a proof)

A proposal changes nothing by itself. "Проверить" sends it to the lab, where it joins the
research variants: walk-forward 3+1 years, live forward test without money, then "да" in
Telegram. The result goes to <memory>/review.json and review.md.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import pathlib
import threading
from collections import defaultdict
from typing import Callable, Dict, List, Optional

from ..studio.spec import DAYS, SpecError, parse
from .memory import r_multiple

MIN_STRATEGY = 10   # trades a strategy needs before its slices are judged
MIN_SLICE = 6       # trades in a slice
BAD_R = -0.15       # mean R per trade of a slice counted as losing
T_BAD = -1.0        # and its t-statistic
DAYS_RU = {"mon": "понедельник", "tue": "вторник", "wed": "среда", "thu": "четверг", "fri": "пятница",
           "sat": "суббота", "sun": "воскресенье"}
SIDE_RU = {"long": "лонги", "short": "шорты"}
FILE = "review.json"


def _session_day(t: dict) -> Optional[str]:
    if not t.get("opened"):
        return None
    return DAYS[(dt.datetime.fromisoformat(t["opened"]) + dt.timedelta(hours=7)).weekday()]


def _r(t: dict) -> float:
    r = r_multiple(t)
    return r if r is not None else 0.0


def _slice_stats(ts: List[dict]) -> dict:
    rs = [_r(t) for t in ts]
    n = len(rs)
    mean = sum(rs) / n if n else 0.0
    sd = math.sqrt(sum((x - mean) ** 2 for x in rs) / (n - 1)) if n > 1 else 0.0
    tstat = mean / (sd / math.sqrt(n)) if sd > 0 else (-99.0 if mean < 0 else 99.0 if mean > 0 else 0.0)
    return {"trades": n, "wins": sum(t["pnl"] > 0 for t in ts), "pnl": round(sum(t["pnl"] for t in ts), 2),
            "avg_r": round(mean, 3), "t": round(tstat, 2)}


SLICES = {
    "weekday": ("день", _session_day, lambda k: DAYS_RU.get(k, k)),
    "side": ("сторона", lambda t: "long" if t["side"] > 0 else "short", lambda k: SIDE_RU[k]),
    "hour": ("час входа", lambda t: f"{dt.datetime.fromisoformat(t['opened']).hour:02d}" if t.get("opened") else None,
             lambda k: f"вход в {k}:xx"),
    "exit": ("выход", lambda t: t.get("why") or "unknown", lambda k: f"выход «{k}»"),
}


def findings(trades: List[dict]) -> List[dict]:
    by: Dict[str, List[dict]] = defaultdict(list)
    for t in trades:
        by[t["sleeve"]].append(t)
    out = []
    for name, ts in sorted(by.items()):
        if len(ts) < MIN_STRATEGY:
            continue
        whole = _slice_stats(ts)
        for kind, (_, key, label) in SLICES.items():
            groups: Dict[str, List[dict]] = defaultdict(list)
            for t in ts:
                k = key(t)
                if k is not None:
                    groups[k].append(t)
            if len(groups) < 2:
                continue
            for k, g in groups.items():
                s = _slice_stats(g)
                rest = _slice_stats([t for t in ts if t not in g]) if len(g) < len(ts) else None
                if s["trades"] < MIN_SLICE or not rest:
                    continue
                if s["avg_r"] <= BAD_R and s["t"] <= T_BAD and s["pnl"] < 0 and rest["avg_r"] > s["avg_r"] + 0.2:
                    tone, verb = "down", "теряет"
                elif kind in ("weekday", "side") and s["avg_r"] >= 0.3 and s["t"] >= 1.5 and whole["avg_r"] < s["avg_r"] - 0.2:
                    tone, verb = "up", "зарабатывает"
                else:
                    continue
                out.append({"strategy": name, "kind": kind, "key": k, "tone": tone, **s, "rest_avg_r": rest["avg_r"],
                            "text": f"{name}: {label(k)} {verb}: {s['trades']} сд, {s['avg_r']:+.2f}R в среднем, "
                                    f"{s['pnl']:+.2f} USD; остальные сделки {rest['avg_r']:+.2f}R."})
    out.sort(key=lambda f: (f["tone"] != "down", f["avg_r"] if f["tone"] == "down" else -f["avg_r"]))
    return out


def _try(spec: dict) -> Optional[dict]:
    try:
        parse(spec)
        return spec
    except SpecError:
        return None


def proposals(found: List[dict], specs: Dict[str, dict]) -> List[dict]:
    """Edits from losing slices: drop a weekday, or keep only the side that earns."""
    out, seen = [], set()
    for f in found:
        spec = specs.get(f["strategy"])
        if not spec or f["tone"] != "down":
            continue
        v, change = copy.deepcopy(spec), None
        if f["kind"] == "weekday":
            days = list(spec.get("days") or DAYS[:5])
            if f["key"] in days and len(days) > 1:
                v["days"] = [d for d in days if d != f["key"]]
                change = f"дни: убрать {DAYS_RU[f['key']]} ({', '.join(days)} → {', '.join(v['days'])})"
        elif f["kind"] == "side":
            keep = "short" if f["key"] == "long" else "long"
            cur = (spec.get("entry") or {}).get("direction", "both")
            if cur == "both":
                v.setdefault("entry", {})["direction"] = keep
                change = f"направление: только {SIDE_RU[keep]} (both → {keep})"
        if not change or not _try(v):
            continue
        key = (f["strategy"], change)
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": f"{f['strategy']}:{f['kind']}:{f['key']}", "strategy": f["strategy"], "source": "память",
                    "why": f["text"], "change": change, "spec": v})
    return out


def _model(chat, mind, st_text: str, found: List[dict], specs: Dict[str, dict]) -> tuple:
    """(conclusions text, extra proposals). Both empty without a model or on any failure."""
    if not chat:
        return "", []
    past = ""
    if mind:
        past = mind.recall("выводы по сделкам и стратегиям Aegis, прошлые анализы памяти", tags=["review", "research"])
    fl = "\n".join(f"- {f['text']}" for f in found[:12]) or "- явных перекосов нет"
    prompt = (
        "Ты аналитик автотрейдера золота Aegis. Ты не торгуешь и не прогнозируешь цену. Ниже статистика живых "
        "сделок по стратегиям и найденные перекосы. Напиши по-русски 4–8 коротких выводов: что работает, что нет, "
        "где мало данных для выводов. Потом, если есть основания, предложи до двух правок стратегий: дни недели, "
        "время, направление, цель, безубыток, фильтр диапазона. Размер риска не меняй. Ответ строго JSON: "
        '{"conclusions": "текст", "edits": [{"strategy": "имя", "why": "...", "spec": {...полный JSON стратегии...}}]}.\n\n'
        f"Статистика:\n{st_text[:4000]}\n\nПерекосы:\n{fl}\n\n"
        f"Стратегии:\n{json.dumps(specs, ensure_ascii=False)[:6000]}"
        + (f"\n\nИз долгой памяти:\n{past[:2500]}" if past else ""))
    try:
        raw = chat([{"role": "user", "content": prompt}]) or ""
    except Exception:
        return "", []
    try:
        d = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
    except ValueError:
        return raw.strip()[:2500], []
    if not isinstance(d, dict):
        return "", []
    extra = []
    for i, e in enumerate((d.get("edits") or [])[:2]):
        name = e.get("strategy") if isinstance(e, dict) else None
        v = e.get("spec") if isinstance(e, dict) else None
        if name not in specs or not isinstance(v, dict):
            continue
        v["name"], v["sizing"] = name, specs[name].get("sizing")  # the model may not touch size
        if "sizing" not in specs[name]:
            v.pop("sizing")
        if v == specs[name] or not _try(v):
            continue
        extra.append({"id": f"{name}:model:{i}", "strategy": name, "source": "модель",
                      "why": str(e.get("why") or "")[:300], "change": "правка модели", "spec": v})
    return str(d.get("conclusions") or "").strip()[:2500], extra


def _check(p: dict, base: dict, bars, cost: float) -> dict:
    from ..studio.backtest import run
    from ..studio.spec import compile_spec

    def one(spec):
        r = run([compile_spec(spec)], bars, cost=cost)
        return {"return_pct": r["return_pct"], "max_dd_pct": r["max_dd_pct"], "profit_factor": r["profit_factor"],
                "trades": r["trades"]}
    return {"base": base.get(p["strategy"]) or one(p["_base_spec"]), "new": one(p["spec"])}


def analyze(trades: List[dict], specs: Dict[str, dict], chat=None, mind=None, bars=None, cost: float = 0.12,
            stats_text: str = "", progress: Callable[[str], None] = lambda s: None) -> dict:
    found = findings(trades)
    props = proposals(found, specs)
    progress("выводы")
    text, extra = _model(chat, mind, stats_text, found, specs)
    props += extra
    if bars:
        base: Dict[str, dict] = {}
        for i, p in enumerate(props, 1):
            progress(f"бэктест правки {i}/{len(props)}")
            p["_base_spec"] = specs[p["strategy"]]
            try:
                p["check"] = _check(p, base, bars, cost)
                base[p["strategy"]] = p["check"]["base"]
            except Exception as e:  # a broken history file must not lose the conclusions
                p["check"] = {"error": f"{type(e).__name__}: {e}"[:200]}
            p.pop("_base_spec", None)
    by: Dict[str, List[dict]] = defaultdict(list)
    for t in trades:
        by[t["sleeve"]].append(t)
    strategies = [{"name": n, **_slice_stats(ts), "enough": len(ts) >= MIN_STRATEGY} for n, ts in sorted(by.items())]
    return {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "trades": len(trades),
            "strategies": strategies, "findings": found, "proposals": props, "conclusions": text}


def describe(r: dict) -> str:
    lines = [f"Анализ памяти: {r['trades']} сделок."]
    thin = [s["name"] for s in r["strategies"] if not s["enough"]]
    if thin:
        lines.append(f"Мало сделок для выводов (меньше {MIN_STRATEGY}): {', '.join(thin)}.")
    for f in r["findings"][:8]:
        lines.append(("❌ " if f["tone"] == "down" else "✅ ") + f["text"])
    if not r["findings"]:
        lines.append("Явных перекосов по дням, сторонам, часам и выходам нет.")
    if r.get("conclusions"):
        lines += ["", r["conclusions"]]
    for p in r["proposals"]:
        c = p.get("check") or {}
        bt = ""
        if "new" in c:
            b, n = c["base"], c["new"]
            bt = f" Бэктест: {b['return_pct']:+.1f}% → {n['return_pct']:+.1f}%, просадка {b['max_dd_pct']:.1f}% → {n['max_dd_pct']:.1f}%."
        lines.append(f"Предложение ({p['source']}) {p['strategy']}: {p['change']}.{bt}")
    if r["proposals"]:
        lines.append("Правка применится только после исследователя: walk-forward, проверка вживую без денег и ваше «да». "
                     "Отправить: кнопка «Проверить» в приложении или /research <стратегия>.")
    return "\n".join(lines)


class Reviewer:
    """One analysis at a time, in a background thread; the app and Telegram both start it."""

    def __init__(self, memory, strategies_dir=None, notify=lambda s: None, chat=None, mind=None, bars_file=None,
                 load_bars=None, cost: float = 0.12, log=print):
        self.memory, self.notify, self.chat, self.mind, self.log = memory, notify, chat, mind, log
        self.strategies = pathlib.Path(strategies_dir) if strategies_dir else None
        self.bars_file, self.cost = bars_file, cost
        self._load_bars = load_bars
        self.file = pathlib.Path(memory.dir) / FILE
        self.job: Optional[threading.Thread] = None
        self.progress = ""
        self.error = ""

    def specs(self) -> Dict[str, dict]:
        out = {}
        for p in sorted(self.strategies.glob("*.json")) if self.strategies and self.strategies.exists() else []:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if d.get("name"):
                out[d["name"]] = d
        return out

    def busy(self) -> bool:
        return bool(self.job and self.job.is_alive())

    def start(self, why="из приложения", wait=False) -> str:
        if self.busy():
            return f"Анализ памяти уже идёт: {self.progress}"
        if not self.memory.trades():
            return "В памяти пока нет сделок: анализировать нечего."
        self.error = ""
        self.job = threading.Thread(target=self._run, args=(why,), daemon=True)
        self.job.start()
        if wait:
            self.job.join()
        return "Начал анализ памяти. Результат пришлю."

    def _run(self, why):
        try:
            self.progress = "читаю память"
            bars = None
            if self.bars_file and pathlib.Path(self.bars_file).exists():
                self.progress = "загружаю историю"
                if self._load_bars is None:
                    from ..studio.backtest import load_bars as lb
                    self._load_bars = lb
                bars = self._load_bars(self.bars_file)
            st = self.memory.stats()
            from .memory import describe as mem_describe

            r = analyze(self.memory.trades(), self.specs(), self.chat, self.mind, bars, self.cost,
                        mem_describe(st, self.memory.stats(60)), progress=lambda s: setattr(self, "progress", s))
            r["why"] = why
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.file)
            text = describe(r)
            self.file.with_suffix(".md").write_text(text, encoding="utf-8")
            if self.mind:
                self.mind.retain(text, context="анализ памяти Aegis", tags=["review"] + [f"strategy:{s['name']}" for s in r["strategies"]],
                                 document_id=f"review-{r['at'][:16]}")
            self.notify("🧠 " + text[:3500])
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"[:200]
            self.log(f"review failed: {e!r}")
            self.notify(f"🧠 Анализ памяти не удался: {self.error}")
        finally:
            self.progress = ""

    def last(self) -> Optional[dict]:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def proposals_for(self, ids: List[str]) -> Dict[str, List[tuple]]:
        """{strategy: [(label, spec)]} for the lab, from the last review."""
        out: Dict[str, List[tuple]] = defaultdict(list)
        for p in (self.last() or {}).get("proposals") or []:
            if p["id"] in ids:
                out[p["strategy"]].append((f"анализ памяти: {p['change']}", p["spec"]))
        return dict(out)

    def text(self) -> str:
        r = self.last()
        return describe(r) if r else "Анализа памяти ещё не было. /review — запустить."

    def view(self) -> dict:
        r = self.last() or {}
        return {"busy": self.busy(), "progress": self.progress, "error": self.error, "at": r.get("at"),
                "trades": r.get("trades", 0), "conclusions": r.get("conclusions", ""),
                "findings": [{k: f[k] for k in ("strategy", "tone", "text")} for f in (r.get("findings") or [])[:12]],
                "proposals": [{k: p.get(k) for k in ("id", "strategy", "source", "why", "change", "check")}
                              for p in (r.get("proposals") or [])[:8]],
                "thin": [s["name"] for s in r.get("strategies") or [] if not s.get("enough")]}
