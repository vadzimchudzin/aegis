"""Portfolio of catalog sleeves chosen on 2008-2018 only, then run unchanged on 2019-2025.

Selection rule (fixed before looking at 2019-2025): every catalog_bt variant with t >= 2 on
2008-2018 at price-list costs, best one per rule (Asia, London range, London 30 min, NY ORB,
Williams). Each sleeve is scaled to 5% yearly volatility using 2008-2018 only. Pre-FOMC and the
post-FOMC follow did not pass the rule (t 1.3 and an effect carried by 2008-14) and are left out.

    python -m aegis_lab.research.catalog_portfolio [--data DIR]
"""

from __future__ import annotations

import argparse
import pathlib

import numpy as np
import pandas as pd

from . import catalog_bt as cb
from .gold_sessions import minutes


def sleeves(m: pd.DataFrame, mk: cb.Mkt, s: str) -> dict[str, pd.Series]:
    return {
        "Asia 18:05": cb.timed(mk, s, 1805, 200, lambda d: d.dayofweek in (1, 2, 3, 4)),
        "London (no band)": cb.range_breakout(mk, s, 2000, 100, 1400, 1400, 2.5, 1.5, 0.6, None,
                                              0.02).net_r,
        "London 30m": cb.range_breakout(mk, s, 300, 330, 1200, 1600, 2.0).net_r,
        "NY ORB 15": cb.range_breakout(mk, s, 930, 945, 1200, 1600, 2.0).net_r,
        "Williams 0.5": cb.williams(mk, s, 0.5, False).net_r,
    }


def _sharpe(x: pd.Series) -> float:
    return x.mean() / x.std() * np.sqrt(252)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(pathlib.Path.home() / "aegis-data" / "hf-xau"))
    a = ap.parse_args()
    m = minutes(pathlib.Path(a.data))
    mk = cb.Mkt(m)
    for s in "AB":
        df = pd.DataFrame({k: v.groupby(level=0).sum() for k, v in sleeves(m, mk, s).items()})
        idx = pd.bdate_range(df.index.min(), df.index.max())
        df = df.reindex(idx).fillna(0)
        isd, osd = df.loc["2008":"2018"], df.loc["2019":"2025"]
        w = 0.05 / (isd.std() * np.sqrt(252))
        print(f"\n## Costs {s}\n\n| Sleeve | Sharpe 2008-18 | Sharpe 2019-25 | weight |\n|---|---|---|---|")
        for k in df:
            unit = "x notional" if k.startswith("Asia") else "% risk/trade"
            val = w[k] if unit == "x notional" else w[k] * 100
            print(f"| {k} | {_sharpe(isd[k]):+.2f} | {_sharpe(osd[k]):+.2f} | {val:.2f} {unit} |")
        p = (df * w).sum(axis=1)
        print("\n| Portfolio | %/yr | vol | Sharpe | max DD | years up |\n|---|---|---|---|---|---|")
        for name, x in (("2008-2018", p.loc["2008":"2018"]), ("2019-2025", p.loc["2019":"2025"])):
            eq = x.cumsum()
            yrs = x.groupby(x.index.year).sum()
            print(f"| {name} | {x.mean() * 252 * 100:+.1f} | {x.std() * np.sqrt(252) * 100:.1f} | "
                  f"{_sharpe(x):+.2f} | {(eq.cummax().clip(lower=0) - eq).max() * 100:.1f}% | "
                  f"{(yrs > 0).sum()}/{len(yrs)} |")
        print("\nBy year, %: " + ", ".join(f"{y} {v:+.1f}" for y, v in
                                          (p.groupby(p.index.year).sum() * 100).items()))


if __name__ == "__main__":
    main()
