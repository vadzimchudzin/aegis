"""Measure the broker's real XAUUSD spread at the catalog's entry and exit minutes.

Run on the Windows computer with MetaTrader 5 open and logged in:

    python -m aegis_lab.bridges.spread_report --login 123456 --server RoboForex-ECN --days 20

The password is asked for (or read from AEGIS_MT5_PASSWORD) and never printed. The report reads
the terminal's own tick history, so it needs no waiting; it prints a table in New York time and
saves it to ~/.aegis/spread-log/profile-<date>.csv. Read-only: it places no orders.
"""

from __future__ import annotations

import argparse
import getpass
import os
from datetime import datetime, timezone
from pathlib import Path

from .mt5_bridge import Bridge, BridgeError


def _fmt(v):
    return "-" if v is None else f"{v:.3f}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--login", type=int, required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--terminal-path")
    ap.add_argument("--server-offset-seconds", type=int,
                    help="broker clock offset in seconds if the terminal's tick times are not UTC")
    a = ap.parse_args()
    password = os.environ.get("AEGIS_MT5_PASSWORD") or getpass.getpass("MT5 password: ")
    bridge = Bridge()
    req = {"login": a.login, "password": password, "server": a.server}
    if a.terminal_path:
        req["terminal_path"] = a.terminal_path
    if a.server_offset_seconds is not None:
        req["server_offset_seconds"] = a.server_offset_seconds
    try:
        info = bridge.connect(req)
        report = bridge.spread_profile({"days": a.days})
    except BridgeError as exc:
        print(f"error: {exc}")
        return 1
    finally:
        bridge.shutdown()
    print(f"{info['account']} · {report['symbol']} · last {report['weekdays']} weekdays · USD per oz\n")
    print("| NY time | days | median | mean | p90 | max |\n|---|---|---|---|---|---|")
    lines = ["ny,days,median,mean,p90,max"]
    for r in report["rows"]:
        print(f"| {r['ny']} | {r['days']} | {_fmt(r['median'])} | {_fmt(r['mean'])} | "
              f"{_fmt(r['p90'])} | {_fmt(r['max'])} |")
        lines.append(",".join([r["ny"], str(r["days"])] + [_fmt(r[k]) for k in ("median", "mean", "p90", "max")]))
    out = Path(os.environ.get("AEGIS_SPREAD_LOG_DIR", Path.home() / ".aegis" / "spread-log"))
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"profile-{datetime.now(timezone.utc):%Y-%m-%d}.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nSaved {path}. Send this table to the team.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
