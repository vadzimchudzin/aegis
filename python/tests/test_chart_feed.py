import datetime as dt
import json
import pathlib
import tempfile
import unittest
from types import SimpleNamespace

from aegis_lab.live import feed
from aegis_lab.live.broker import PaperBroker
from aegis_lab.live.engine import RiskLimits, RiskManager, RiskState, Trader
from aegis_lab.live.sleeves import Bar, RangeBreakout, at


class FakeMt5:
    TIMEFRAME_M5 = 5
    TIMEFRAME_H1 = 16385
    ACCOUNT_TRADE_MODE_DEMO = 0
    ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2

    def __init__(self, up=True):
        self.up, self.asked = up, []

    def initialize(self, **kw):
        self.kw = kw
        return self.up

    def shutdown(self):
        pass

    def last_error(self):
        return (-10003, "not found")

    def account_info(self):
        return SimpleNamespace(login=7, server="RoboForex-ECN", name="Andy", company="RoboForex", currency="USD",
                               balance=10_000.0, equity=10_050.0, margin_free=9_000.0, leverage=500,
                               trade_mode=0, margin_mode=2)

    def symbol_select(self, name, on):
        return name == "XAUUSD"

    def symbol_info_tick(self, name):
        return SimpleNamespace(time=1_790_000_000 + 7 * 3600, bid=4290.0, ask=4290.3)

    def copy_rates_from_pos(self, symbol, tf, start, count):
        self.asked.append((tf, count))
        base = 1_790_000_000 + 7 * 3600
        return [{"time": base + i * 300, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "tick_volume": 9}
                for i in range(3)]


class ChartFeedTest(unittest.TestCase):
    def test_snapshot_is_in_new_york_time_with_the_account(self):
        mt5 = FakeMt5()
        snap = feed.snapshot(mt5, "XAUUSD", 7, {"tf": "M5", "count": 3})
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["bars"][0][0], 1_790_000_000)
        self.assertEqual(snap["tick"]["t"], 1_790_000_000)
        self.assertEqual(snap["account"]["login"], 7)
        self.assertTrue(snap["account"]["demo"])
        self.assertTrue(snap["account"]["hedging"])

    def test_request_picks_timeframe_and_clamps_count(self):
        with tempfile.TemporaryDirectory() as d:
            req = pathlib.Path(d) / "req.json"
            req.write_text(json.dumps({"tf": "H1", "count": 99_999}))
            self.assertEqual(feed.read_request(req), {"tf": "H1", "count": feed.MAX_BARS, "footprint": False})
            req.write_text(json.dumps({"tf": "W7"}))
            self.assertEqual(feed.read_request(req)["tf"], "M5")

    def test_run_writes_a_problem_when_the_terminal_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "chart.json"
            feed.run(FakeMt5(up=False), out, None, "XAUUSD", 7, every=0.0, rounds=1)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(data["ok"])
            self.assertIn("MT5", data["problem"])

    def test_run_passes_the_account_to_the_terminal(self):
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "chart.json"
            mt5 = FakeMt5()
            feed.run(mt5, out, None, "XAUUSD", 7, login=7, password="x", server="S", terminal="C:/mt5.exe",
                     every=0.0, rounds=1)
            self.assertEqual(mt5.kw, {"path": "C:/mt5.exe", "login": 7, "password": "x", "server": "S"})
            self.assertEqual(len(json.loads(out.read_text(encoding="utf-8"))["bars"]), 3)


class TradeMarksTest(unittest.TestCase):
    def test_every_decision_leaves_a_chart_mark_with_a_reason(self):
        orb = RangeBreakout("ny_orb15", 0.5, r0=930, r1=945, w1=1200, x=1600, target_r=2.0)
        br = PaperBroker(10_000)
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "state.json"
            tr = Trader(br, [orb], RiskManager(RiskLimits(), RiskState()), path, log=lambda s: None)
            day = dt.datetime(2026, 3, 3, 9, 0)
            bars = [Bar(day + dt.timedelta(minutes=i), 2000, 2001, 1999, 2000) for i in range(45)]
            bars += [Bar(day + dt.timedelta(minutes=45 + i), 2000 + i, 2001 + i, 1999.5 + i, 2000.5 + i)
                     for i in range(10)]
            for b in bars:
                br.set_price(b.o)
                tr.step(b.t, br.bars(3000))
                br.feed(b)
            kinds = [m["kind"] for m in tr.marks]
            self.assertEqual(kinds[:3], ["order", "fill", "exit"])
            self.assertTrue(all(m.get("reason") for m in tr.marks))
            self.assertEqual(tr.marks[2]["side"], 1)
            self.assertGreater(tr.marks[2]["pnl"], 0)
            self.assertEqual(tr.status()["marks"], tr.marks)
            tr2 = Trader(br, [orb], RiskManager(RiskLimits(), RiskState()), path, log=lambda s: None)
            self.assertEqual(tr2.marks, tr.marks)  # marks survive a restart


if __name__ == "__main__":
    unittest.main()


class FootprintTests(unittest.TestCase):
    def test_tick_rule_levels_delta_and_cumulative(self):
        from aegis_lab.live.feed import footprint
        ticks = [(0, 10.0, 0), (5, 10.1, 0), (10, 10.2, 0), (20, 10.1, 0), (30, 10.1, 0),  # bar 0
                 (61, 10.0, 0), (70, 9.9, 2)]                                          # bar 60
        fp = footprint(ticks, [0, 60], 60, 0.1)
        b0, b1 = fp["bars"]
        self.assertEqual((b0["buy"], b0["sell"]), (3, 2))  # first tick counts as buy, flat tick keeps sell
        self.assertEqual(b0["delta"], 1)
        self.assertEqual(b0["poc"], 10.1)
        self.assertEqual(b1["delta"], -3)
        self.assertEqual(b1["cum"], -2)
        self.assertIn([10.1, 1, 2], b0["levels"])

    def test_ticks_outside_the_bars_are_ignored(self):
        from aegis_lab.live.feed import footprint
        self.assertEqual(footprint([(500, 1.0, 0)], [0], 60, 0.1)["bars"], [])
