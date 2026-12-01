"""Walk-forward check of the catalog sleeves on recent markets, 2015 to November 2026.

Two questions:
1. Does the fixed six-sleeve portfolio (chosen on 2008-2018 in catalog_portfolio) still make
   money on data nobody has looked at: March 2025 - November 2026?
2. Is it better to choose sleeves on the last 3 years only than on all history? Each test year Y
   picks, per strategy family, the variant with the best train t-stat if t >= 1.5, using either
   the 3 years before Y or all years 2008..Y-1. Weights scale each sleeve to 5% yearly volatility
   on the same train window. Nothing from year Y is used to pick or size.

Data: cached 1-minute bars to Feb 2025, the Hugging Face file to 1 Oct 2025, HistData M1 bars from
huggingface.co/datasets/vichetkao/xauusd_dataset_2026 to 9 Jan 2026, then Dukascopy BID ticks
(github.com/Touhid-HZ/xauusd-tick-data-2026) resampled to 1 minute, to 11 Nov 2026.
All UTC sources are converted to New York time.

    python -m aegis_lab.research.walk_forward [--data DIR] [--duka DIR]
"""

from __future__ import annotations

import argparse
import pathlib

import numpy as np
import pandas as pd

from . import catalog_bt as cb
from .gold_sessions import minutes

def minutes_ext(data: pathlib.Path, duka: pathlib.Path) -> pd.DataFrame:
    base = minutes(data)
    rows = []
    with (data / "XAU_1m_data.jsonl").open("rb") as f:
        for line in f:
            if line[9:16] < b"2025.02":
                continue
            import orjson

            r = orjson.loads(line)
            rows.append((r["Date"], r["Open"], r["High"], r["Low"], r["Close"]))
    hf = pd.DataFrame(rows, columns=["d", "o", "h", "l", "c"])
    hf["ny"] = pd.to_datetime(hf.d, format="%Y.%m.%d %H:%M") - pd.Timedelta(hours=7)
    hf = hf.drop(columns="d").set_index("ny")
    hf = hf[hf.index >= base.index.max() + pd.Timedelta(minutes=1)]
    parts = [base, hf]
    for f in ("m1_vk_tail.parquet", "m1_2026_tick.parquet"):
        x = pd.read_parquet(duka / f)
        x.index = x.index.tz_convert("America/New_York").tz_localize(None)
        x.index.name = "ny"
        parts.append(x[x.index > parts[-1].index.max()])
    m = pd.concat(parts)
    m = m[~m.index.duplicated()].sort_index()
    return m


def candidates(m: pd.DataFrame, mk: cb.Mkt, s: str) -> dict[tuple[str, str], pd.Series]:
    """(family, variant) -> per-trade return series (log return or R), as in catalog_bt."""
    rb = cb.range_breakout
    out = {
        ("Asia", "18:05"): cb.timed(mk, s, 1805, 200, lambda d: d.dayofweek in (1, 2, 3, 4)),
        ("Asia", "18:30"): cb.timed(mk, s, 1830, 200, lambda d: d.dayofweek in (1, 2, 3, 4)),
        ("London range", "band"): rb(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6, (0.3, 1.6), 0.02).net_r,
        ("London range", "no band"): rb(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6, None, 0.02).net_r,
        ("London 30m", "plain"): rb(mk, s, 300, 330, 1200, 1600, 2.0).net_r,
        ("London 30m", "stop>=10%ADR"): rb(mk, s, 300, 330, 1200, 1600, 2.0, min_stop_adr=0.10).net_r,
        ("Williams", "0.5"): cb.williams(mk, s, 0.5, False).net_r,
        ("Williams", "0.7"): cb.williams(mk, s, 0.7, False).net_r,
        ("Williams", "0.5 trend"): cb.williams(mk, s, 0.5, True).net_r,
        ("Williams", "0.7 trend"): cb.williams(mk, s, 0.7, True).net_r,
    }
    for n, w in ((1, 1000), (15, 1200), (30, 1200), (60, 1200), (180, 1530)):
        r1 = 930 + (n // 60) * 100 + n % 60
        out[("NY ORB", f"{n} min")] = rb(mk, s, 930, r1, w, 1600, 2.0).net_r
    for n in (20, 55):
        for vf in (False, True):
            out[("Donchian M15", f"N={n}{' ATR' if vf else ''}")] = cb.donchian_m15(m, s, n, vf).net_r
    out[("Daily breakout", "20/10 SMA200")] = cb.turtle_regime(cb.daily_bars(mk), s).net_r
    return out


FIXED = [("Asia", "18:05"), ("London range", "no band"), ("London 30m", "plain"),
         ("NY ORB", "15 min"), ("Williams", "0.5")]


def tstat(x: pd.Series) -> float:
    a = x[x != 0]
    return a.mean() / a.std() * np.sqrt(len(a)) if len(a) > 10 and a.std() > 0 else 0.0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(pathlib.Path.home() / "aegis-data" / "hf-xau"))
    ap.add_argument("--duka", default=str(pathlib.Path.home() / "aegis-data"))
    a = ap.parse_args()
    m = minutes_ext(pathlib.Path(a.data), pathlib.Path(a.duka))
    print(f"Data {m.index.min():%Y-%m-%d} .. {m.index.max():%Y-%m-%d %H:%M} NY, {len(m):,} minutes")
    mk = cb.Mkt(m)
    end = m.index.max().year
    for s in "AB":
        raw = candidates(m, mk, s)
        idx = pd.bdate_range("2008-01-02", m.index.max().normalize())
        df = pd.DataFrame({k: v.groupby(level=0).sum() for k, v in raw.items()}).reindex(idx).fillna(0)
        df.columns = pd.MultiIndex.from_tuples(df.columns)
        print(f"\n## Costs {s}\n")

        # 1. fixed portfolio, weights from 2008-2018, on the untouched holdout
        w = 0.05 / (df.loc["2008":"2018", FIXED].std() * np.sqrt(252))
        fx = (df[FIXED] * w).sum(axis=1)
        print("Fixed six-sleeve portfolio (chosen on 2008-2018). %/yr by year: " + ", ".join(
            f"{y} {v:+.1f}" for y, v in (fx.loc["2015":].groupby(fx.loc["2015":].index.year).sum() * 100).items()))
        h = fx.loc["2025-03-01":]
        print(f"Untouched holdout {h.index.min():%Y-%m-%d}..{h.index.max():%Y-%m-%d}: "
              f"{h.sum() * 100:+.1f}% total, Sharpe {h.mean() / h.std() * np.sqrt(252):+.2f}")
        print("Per sleeve on holdout (t-stat of trades): " + "; ".join(
            f"{k[0]} {k[1]} {h_ * 100:+.1f}% (t {tstat(df.loc['2025-03-01':, k]):+.1f})"
            for k, h_ in (df.loc["2025-03-01":, FIXED] * w).sum().items()))

        # 2. walk-forward selection
        print("\n| Test year | 3-year pick | 3y %/yr | All-history pick | all %/yr |\n|---|---|---|---|---|")
        res = {"3y": [], "all": []}
        for y in range(2015, end + 1):
            row = [str(y)]
            for name, start in (("3y", y - 3), ("all", 2008)):
                tr = df.loc[str(start):str(y - 1)]
                te = df.loc[str(y)]
                ts = {k: tstat(tr[k]) for k in df.columns}
                pick = []
                for fam in dict.fromkeys(k[0] for k in df.columns):
                    best = max((k for k in df.columns if k[0] == fam), key=lambda k: ts[k])
                    if ts[best] >= 1.5:
                        pick.append(best)
                if pick:
                    ww = 0.05 / (tr[pick].std() * np.sqrt(252))
                    p = (te[pick] * ww).sum(axis=1)
                else:
                    p = te.iloc[:, 0] * 0
                res[name].append(p)
                row += [", ".join(f"{f} {v}" for f, v in pick) or "none", f"{p.sum() * 100:+.1f}"]
            print("| " + " | ".join(row) + " |")
        for name, ps in res.items():
            p = pd.concat(ps)
            for lab, x in (("2015-2026", p), ("2020-2026", p.loc["2020":])):
                eq = x.cumsum()
                print(f"{name} window, {lab}: {x.mean() * 252 * 100:+.1f}%/yr, Sharpe "
                      f"{x.mean() / x.std() * np.sqrt(252):+.2f}, max DD "
                      f"{(eq.cummax() - eq).max() * 100:.1f}%")


if __name__ == "__main__":
    main()
