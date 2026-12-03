"""Catalog batch 2: do the macro and flow filters (catalog #12, #14, #15, #17, #20) improve the
sleeves that survived batch 1?

Each filter is fixed in advance from the catalog text, uses only data published before the trade
(FRED series lagged 2 business days, COT from the Monday after the Tuesday report), and is
applied to the same five sleeves as catalog_portfolio. A filter counts as useful only if it
raises the Sharpe ratio both on 2008-2018 and on 2019-2025.

    python -m aegis_lab.research.catalog_filters [--data DIR] [--macro DIR]

Needs fred_DFII10.csv, fred_DTWEXBGS.csv and cot_gold.csv (CFTC disaggregated, code 088691)
in --macro.
"""

from __future__ import annotations

import argparse
import pathlib

import numpy as np
import pandas as pd

from . import catalog_bt as cb
from .gold_sessions import minutes


def _fred(path: pathlib.Path) -> pd.Series:
    df = pd.read_csv(path)
    s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(df.iloc[:, 0])
    return s.dropna()


def _known(s: pd.Series, days: pd.DatetimeIndex, lag_bdays: int) -> pd.Series:
    """Value of s that was public before each trading day (published lag_bdays later)."""
    s = s.copy()
    s.index = s.index + pd.offsets.BDay(lag_bdays)
    return s.reindex(days, method="ffill")


def states(mk: cb.Mkt, macro: pathlib.Path) -> pd.DataFrame:
    days = pd.DatetimeIndex(mk.days)
    out = pd.DataFrame(index=days)
    # 14: real rates and dollar, 20-business-day change.
    rr = _fred(macro / "fred_DFII10.csv")
    usd = _fred(macro / "fred_DTWEXBGS.csv")
    rr20 = _known(rr - rr.shift(20), days, 2)
    usd20 = _known(np.log(usd).diff(20), days, 2)
    out["macro"] = np.select([(rr20 < 0) & (usd20 < 0), (rr20 > 0) & (usd20 > 0)], [1, -1], 0)
    out.loc[rr20.isna() | usd20.isna(), "macro"] = 0
    # 15: managed-money net long as % of open interest, 3-year percentile.
    cot = pd.read_csv(macro / "cot_gold.csv", parse_dates=["date"]).set_index("date").sort_index()
    net = (cot.mml - cot.mms) / cot.oi
    pct = net.rolling(156, min_periods=104).apply(lambda x: (x[:-1] < x[-1]).mean(), raw=True)
    pct.index = pct.index + pd.Timedelta(days=6)        # Tuesday data, usable from Monday
    p = pct.reindex(days, method="ffill")
    out["cot"] = np.select([p > 0.9, p < 0.1], [-1, 1], 0)  # -1: crowd long, no new longs
    # 12: 12-month time-series momentum of gold (daily close of the session).
    close = pd.Series(mk.c[mk.end - 1], index=days)
    mom = np.log(close).diff(252).shift(1)
    out["trend"] = np.sign(mom).fillna(0).astype(int)
    # 20: NFP day (first Friday of the month; BLS moves it a few times a decade) or FOMC day.
    first_fri = (days.dayofweek == 4) & (days.day <= 7)
    out["news"] = first_fri
    out["month"] = days.month
    return out


FILTERS = {
    "none": lambda st, side: 1.0,
    "#12 trend 12m: trade only with it": lambda st, side: float(side == 0 or st.trend == 0 or side == st.trend),
    "#14 rates+USD: block against": lambda st, side: float(side == 0 or st.macro == 0 or side == st.macro),
    "#14 rates+USD: size 1 / 0.5 / 0": lambda st, side: (1.0 if side == 0 else
                                                         {1: 1.0, 0: 0.5, -1: 0.0}[int(side * st.macro)]),
    "#15 COT extreme: no crowd side": lambda st, side: float(not (side == 1 and st.cot == -1)
                                                             and not (side == -1 and st.cot == 1)),
    "#17 season: half size May-Jul": lambda st, side: 0.5 if st.month in (5, 6, 7) else 1.0,
    "#20 skip NFP day": lambda st, side: 0.0 if st.news else 1.0,
}


def sleeve_trades(mk: cb.Mkt, s: str, fomc: set) -> dict[str, pd.DataFrame]:
    """Per-trade frames with columns side and ret (R, or log return for timed sleeves)."""
    asia = cb.timed(mk, s, 1805, 200, lambda d: d.dayofweek in (1, 2, 3, 4))
    pre = cb.timed(mk, s, 200, 1355, lambda d: d in fomc)
    out = {"Asia 18:05": pd.DataFrame({"side": 1, "ret": asia}),
           "Pre-FOMC": pd.DataFrame({"side": 1, "ret": pre})}
    for name, t in (("London range", cb.range_breakout(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6,
                                                        None, 0.02)),
                    ("London 30m", cb.range_breakout(mk, s, 300, 330, 1200, 1600, 2.0)),
                    ("NY ORB 15", cb.range_breakout(mk, s, 930, 945, 1200, 1600, 2.0)),
                    ("Williams 0.5", cb.williams(mk, s, 0.5, False))):
        out[name] = pd.DataFrame({"side": t.side, "ret": t.net_r})
    return out


def _sharpe(x: pd.Series) -> float:
    return float(x.mean() / x.std() * np.sqrt(252)) if x.std() > 0 else 0.0


def apply(trades: pd.DataFrame, st: pd.DataFrame, f) -> pd.Series:
    w = [f(st.loc[d], side) if d in st.index else 1.0 for d, side in zip(trades.index, trades.side)]
    return (trades.ret * np.asarray(w)).groupby(level=0).sum()


def main() -> None:
    ap = argparse.ArgumentParser()
    home = pathlib.Path.home() / "aegis-data"
    ap.add_argument("--data", default=str(home / "hf-xau"))
    ap.add_argument("--macro", default=str(home))
    a = ap.parse_args()
    data, macro = pathlib.Path(a.data), pathlib.Path(a.macro)
    m = minutes(data)
    mk = cb.Mkt(m)
    fomc = set(pd.to_datetime(pd.read_csv(data / "fomc_2008_2025.csv").date))
    st = states(mk, macro)
    bdays = pd.bdate_range(st.index.min(), st.index.max())
    for s in "AB":
        tr = sleeve_trades(mk, s, fomc)
        base = {k: apply(v, st, FILTERS["none"]).reindex(bdays).fillna(0) for k, v in tr.items()}
        w = {k: 0.05 / (v.loc["2008":"2018"].std() * np.sqrt(252)) for k, v in base.items()}
        print(f"\n## Costs {s}: Sharpe 2008-18 / 2019-25 per sleeve, then portfolio (6 sleeves)\n")
        print("| Filter | " + " | ".join(tr) + " | Portfolio | kept |")
        print("|---|" + "---|" * (len(tr) + 2))
        for fname, f in FILTERS.items():
            cells, port, kept, total = [], 0, 0.0, 0
            for k, v in tr.items():
                x = apply(v, st, f).reindex(bdays).fillna(0)
                ws = [f(st.loc[d], sd) if d in st.index else 1.0 for d, sd in zip(v.index, v.side)]
                kept += float(np.sum(ws))
                total += len(ws)
                cells.append(f"{_sharpe(x.loc['2008':'2018']):+.2f} / {_sharpe(x.loc['2019':'2025']):+.2f}")
                port = port + x * w[k]
            pi, po = port.loc["2008":"2018"], port.loc["2019":"2025"]
            print(f"| {fname} | " + " | ".join(cells) +
                  f" | {_sharpe(pi):+.2f} / {_sharpe(po):+.2f} ({po.mean() * 252 * 100:+.1f}%/yr) | "
                  f"{kept / total:.0%} |")
        x = sum(base[k] * w[k] for k in base)
        by_month = x.groupby(x.index.month)
        print("\nPortfolio mean by month, %/month, 2008-18 vs 2019-25: " + ", ".join(
            f"{mo}: {x.loc['2008':'2018'][x.loc['2008':'2018'].index.month == mo].sum() / 11 * 100:+.1f}"
            f"/{x.loc['2019':'2025'][x.loc['2019':'2025'].index.month == mo].sum() / 6.17 * 100:+.1f}"
            for mo in by_month.groups))


if __name__ == "__main__":
    main()
