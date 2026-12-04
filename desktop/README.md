# AEGIS desktop

AEGIS is level 2 of the product line: the autotrader with its risk manager, the strategy studio with
backtests, the agents (trade memory, Telegram operator, repair, researcher) and the stalker swarm.
It has its own Windows installer (`AEGIS-Setup-*.exe`).

GOLD-3Po (vadzimchudzin/gold-3Po-) is level 1, sold separately: zones and footprint only. When it is
installed on the same computer, AEGIS plugs it in as a module: it finds the install (default folder
or the uninstall entry in the registry), opens it, and reads its liquidity zones from GOLD-3Po's local
API on 127.0.0.1 (`/health`, `/v1/license/status`, `/v1/chart/zones`). GOLD-3Po's licence still applies.

- `electron/` — the shell: trader, studio and agents processes (`aegis-*.js`), the GOLD-3Po module (`g3po-module.js`).
- `ui/` — the window.
- `aegis_trader.py` — the Python entry point; PyInstaller builds `aegis-trader.exe` from it with `../python/aegis_lab`.
- `ci/aegis-desktop.yml` — the installer workflow. Copy it to `.github/workflows/` (the agent cannot write workflow files).

From a checkout: `npm install`, then `npm start` (Python 3.10 through `py -3.10`, or set `AEGIS_PYTHON`).
Tests: `npm test`, `npm run check`.
