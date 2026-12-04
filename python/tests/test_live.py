import datetime as dt
import pathlib
import tempfile
import unittest

from aegis_lab.live.broker import PaperBroker
from aegis_lab.live.engine import RiskLimits, RiskManager, RiskState, Trader, in_quiet, parse_quiet
from aegis_lab.live.sleeves import Bar, RangeBreakout, Timed, at, session_of


def flat_bars(start, n, px=2000.0, rng=1.0):
    return [Bar(start + dt.timedelta(minutes=i), px, px + rng, px - rng, px) for i in range(n)]


def run(trader, broker, bars):
    for b in bars:
        broker.set_price(b.o)
        trader.step(b.t, broker.bars(3000))
        broker.feed(b)


class SessionTest(unittest.TestCase):
    def test_session_starts_at_17_ny(self):
        self.assertEqual(session_of(dt.datetime(2026, 3, 2, 16, 59)), dt.date(2026, 3, 2))
        self.assertEqual(session_of(dt.datetime(2026, 3, 2, 17, 0)), dt.date(2026, 3, 3))
        self.assertEqual(at(dt.date(2026, 3, 3), 1805), dt.datetime(2026, 3, 2, 18, 5))
        self.assertEqual(at(dt.date(2026, 3, 3), 930), dt.datetime(2026, 3, 3, 9, 30))


class TraderTest(unittest.TestCase):
    def make(self, sleeves, limits=None, path=None):
        br = PaperBroker(10_000, cost_rt=0, slip=0, spread=0.3)
        tr = Trader(br, sleeves, RiskManager(limits or RiskLimits(), RiskState()), path, log=lambda s: None)
        return br, tr

    def orb(self):
        return RangeBreakout("ny_orb15", 0.5, r0=930, r1=945, w1=1200, x=1600, target_r=2.0)

    def test_breakout_long_hits_target_and_cancels_other_leg(self):
        br, tr = self.make([self.orb()])
        day = dt.datetime(2026, 3, 3, 9, 0)
        bars = flat_bars(day, 45)  # 9:00-9:44, range 1999-2001
        up = [Bar(day + dt.timedelta(minutes=45 + i), 2000 + i, 2001 + i, 1999.5 + i, 2000.5 + i)
              for i in range(10)]
        run(tr, br, bars + up)
        self.assertEqual(br.orders(), [])
        self.assertEqual(len(br.closed), 1)
        c = br.closed[0]
        self.assertEqual((c["side"], c["why"]), (1, "target"))
        self.assertAlmostEqual(c["exit"], 2001 + 2 * 2.0)
        self.assertAlmostEqual(c["pnl"] / 10_000 * 100, 0.5 * 2, places=1)  # 2R at 0.5% risk

    def test_time_exit_closes_open_position(self):
        br, tr = self.make([self.orb()])
        day = dt.datetime(2026, 3, 3, 9, 0)
        bars = flat_bars(day, 45)
        bars.append(Bar(day + dt.timedelta(minutes=45), 2000, 2001.5, 2000, 2001.2))
        bars += flat_bars(bars[-1].t + dt.timedelta(minutes=1), 7 * 60, px=2001.4, rng=0.1)
        run(tr, br, bars)
        self.assertEqual(br.positions(), [])
        self.assertEqual(br.closed[-1]["why"], "time")
        self.assertLess(br.closed[-1]["closed"], dt.datetime(2026, 3, 3, 16, 1))

    def test_daily_loss_halts_and_flattens(self):
        lim = RiskLimits(daily_loss_pct=1.0)
        br, tr = self.make([Timed("asia", 1.0, enter=1805, leave=200)], lim)
        start = dt.datetime(2026, 3, 2, 18, 0)  # Tuesday session
        bars = flat_bars(start, 10)
        bars += [Bar(start + dt.timedelta(minutes=10 + i), 2000 - 5 * i, 2000 - 5 * i, 2000 - 5 * i - 5,
                     2000 - 5 * i - 5) for i in range(10)]
        run(tr, br, bars)
        self.assertEqual(br.positions(), [])
        self.assertEqual(tr.risk.st.halted, "day")
        self.assertGreater(br.equity(), 10_000 * 0.97)

    def test_quiet_hours_block_entries_then_trading_resumes(self):
        br, tr = self.make([Timed("asia", 1.0, enter=1805, leave=200)])
        tr.control.quiet = parse_quiet("18:00-18:30")
        run(tr, br, flat_bars(dt.datetime(2026, 3, 2, 17, 55), 20))  # 17:55-18:14, entry at 18:05 is quiet
        self.assertEqual(br.positions(), [])
        self.assertTrue(tr.status()["quiet"])
        run(tr, br, flat_bars(dt.datetime(2026, 3, 2, 18, 30), 2))
        self.assertFalse(tr.status()["quiet"])

    def test_quiet_hours_close_open_trades(self):
        br, tr = self.make([Timed("asia", 1.0, enter=1805, leave=200)])
        tr.control.quiet = parse_quiet("18:20-18:40")
        run(tr, br, flat_bars(dt.datetime(2026, 3, 2, 18, 0), 15))
        self.assertEqual(len(br.positions()), 1)
        run(tr, br, flat_bars(dt.datetime(2026, 3, 2, 18, 15), 10))
        self.assertEqual(br.positions(), [])

    def test_quiet_parse_and_midnight(self):
        q = parse_quiet("22:00-02:00, 12:30-13:00")
        self.assertEqual(q, [(1320, 120), (750, 780)])
        self.assertTrue(in_quiet(dt.datetime(2026, 3, 2, 23, 0), q))
        self.assertTrue(in_quiet(dt.datetime(2026, 3, 2, 1, 59), q))
        self.assertFalse(in_quiet(dt.datetime(2026, 3, 2, 2, 0), q))
        with self.assertRaises(ValueError):
            parse_quiet("25:00-01:00")

    def test_wide_spread_blocks_entry(self):
        br, tr = self.make([Timed("asia", 1.0, enter=1805, leave=200)], RiskLimits(max_spread=0.2))
        run(tr, br, flat_bars(dt.datetime(2026, 3, 2, 18, 0), 20))
        self.assertEqual(br.positions(), [])

    def test_state_survives_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "state.json"
            br, tr = self.make([self.orb()], path=path)
            day = dt.datetime(2026, 3, 3, 9, 0)
            run(tr, br, flat_bars(day, 45) + flat_bars(day + dt.timedelta(minutes=45), 2, rng=0.1))
            self.assertEqual(len(br.orders()), 2)
            tr2 = Trader(br, [self.orb()], RiskManager(RiskLimits(), RiskState()), path, log=lambda s: None)
            run(tr2, br, flat_bars(day + dt.timedelta(minutes=47), 3, rng=0.1))
            self.assertEqual(len(br.orders()), 2)  # no second pair after the restart

    def test_early_close_cancels_orders_and_closes_positions(self):
        br, tr = self.make([self.orb()])
        day = dt.datetime(2026, 3, 3, 9, 0)
        bars = flat_bars(day, 45) + flat_bars(day + dt.timedelta(minutes=45), 2, rng=0.1)
        run(tr, br, bars)
        self.assertEqual(len(br.orders()), 2)
        # data stops at 9:47 (holiday early close); the next bar is the next session
        run(tr, br, flat_bars(dt.datetime(2026, 3, 3, 18, 0), 2, rng=0.1))
        self.assertEqual(br.orders(), [])
        self.assertEqual(br.positions(), [])

    def test_drawdown_ladder_shrinks_size(self):
        rm = RiskManager(RiskLimits(), RiskState(peak=100_000))
        self.assertEqual(rm.size_mult(95_000), 1.0)
        self.assertEqual(rm.size_mult(88_000), 0.5)
        self.assertEqual(rm.size_mult(84_000), 0.25)


if __name__ == "__main__":
    unittest.main()
