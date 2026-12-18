"""Entry point of the AEGIS desktop backend (PyInstaller builds aegis-trader.exe from this file).

    aegis-trader.exe [trader options]            trade (see aegis_lab.live)
    aegis-trader.exe optimize [options]          GA / walk-forward parameter search
    aegis-trader.exe backtest [backtest options] backtest strategy files (see aegis_lab.studio)
    aegis-trader.exe agents --config FILE        trade memory, Telegram operator, repair agent
    aegis-trader.exe feed --out FILE             chart candles, quote and account for the app
    aegis-trader.exe audit JOURNAL [--csv F] [--json F]  check the decision journal, export it
"""
import pathlib
import sys

# From a checkout the package sits in ../python; the packaged build has it bundled.
_repo_python = pathlib.Path(__file__).resolve().parent.parent / "python"
if (_repo_python / "aegis_lab").is_dir() and str(_repo_python) not in sys.path:
    sys.path.insert(0, str(_repo_python))


def main(argv):
    if argv and argv[0] == "optimize":
        from aegis_lab.studio.optimize import main as optimize

        return optimize(argv[1:])
    if argv and argv[0] == "backtest":
        from aegis_lab.studio.backtest import main as backtest

        return backtest(argv[1:])
    if argv and argv[0] == "feed":
        from aegis_lab.live.feed import main as feed

        return feed(argv[1:])
    if argv and argv[0] == "audit":
        from aegis_lab.live.audit import main as audit

        return audit(argv[1:])
    if argv and argv[0] == "agents":
        from aegis_lab.agents.__main__ import main as agents

        return agents(argv[1:])
    from aegis_lab.live.__main__ import main as live

    sys.argv = [sys.argv[0], *argv]
    return live()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()  # the optimizer runs backtests in worker processes of this same exe
    raise SystemExit(main(sys.argv[1:]))
