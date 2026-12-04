import datetime as dt
import json
import pathlib
import unittest

from aegis_lab.live.sleeves import Bar, session_of
from aegis_lab.studio import zones
from aegis_lab.studio.spec import SpecError, compile_spec

from aegis_lab.live.broker import PaperBroker
from aegis_lab.live.engine import RiskLimits, RiskManager, RiskState, Trader

from test_studio import walk

DATA = pathlib.Path(__file__).parent / "data" / "g3po_zones_js.json"


def zone_file(**entry):
    e = {"type": "zone", "mode": "bounce", "from": "00:00", "to": "16:00", "min_strength": 0.0}
    e.update(entry)
    return {"name": "g3po_zone", "sizing": {"risk_pct": 0.5}, "entry": e, "target": {"r": 2}, "exit_at": "16:30"}


def closed_trades(sleeves, bars):
    br = PaperBroker(50_000, cost_rt=0.12, slip=0.03, spread=0.3)
    tr = Trader(br, sleeves, RiskManager(RiskLimits(), RiskState()), None, log=lambda s: None)
    for b in bars:
        br.set_price(b.o)
        tr.step(b.t, br.bars(3000))
        br.feed(b)
    return br.closed


class ZoneParityTests(unittest.TestCase):
    def test_same_zones_as_g3po(self):
        # cases captured from GOLD-3Po market-engine.js detectLiquidityZones on real M15 gold
        for case in json.loads(DATA.read_text()):
            got = [[z["side"], z["low"], z["high"], z["strength"], z["state"]] for z in zones.detect(case["bars"])]
            self.assertEqual(got, case["zones"])

    def test_check_rejects_bad_settings(self):
        self.assertEqual(zones.check({"pivotWidth": 3})["pivotWidth"], 3)
        for bad in ({"pivotWidth": 9}, {"nope": 1}, {"useWeek": 1}, {"pivotWidth": 2.5}):
            with self.assertRaises(ValueError):
                zones.check(bad)

    def test_slot_is_aligned(self):
        t = dt.datetime(2026, 3, 2, 10, 47)
        self.assertEqual(zones.slot(t, 60), dt.datetime(2026, 3, 2, 10, 0))
        self.assertEqual(zones.slot(t, 15), dt.datetime(2026, 3, 2, 10, 45))

    def test_candles_group_on_utc_boundaries(self):
        b = [Bar(dt.datetime(2026, 3, 2, 10, m), 1, 2, 0.5, 1.5) for m in range(30)]
        cs = zones.candles(b, 15)
        self.assertEqual(len(cs), 2)
        self.assertEqual(cs[0]["t"] % 900, 0)


class ZoneSpecTests(unittest.TestCase):
    def test_parse(self):
        sl = compile_spec(zone_file(zones={"maxZones": 5}))
        self.assertEqual(sl.spec.stop, "zone")
        self.assertEqual(sl.spec.zone_opts["maxZones"], 5)
        for bad in ({"mode": "fade"}, {"tf_min": 7}, {"zones": {"x": 1}}, {"from": None}):
            with self.assertRaises(SpecError):
                compile_spec(zone_file(**bad))
        with self.assertRaises(SpecError):
            compile_spec({**zone_file(), "stop": {"type": "range_opposite"}})

    def test_trades_in_window_with_stops_beyond_zone(self):
        for mode in ("bounce", "sweep"):
            closed = closed_trades([compile_spec(zone_file(mode=mode))], walk(n_days=20))
            self.assertTrue(closed, mode)
            per_day = {}
            for c in closed:
                # the broker stamps a fill with the last closed bar, one minute before the decision
                t = c["opened"] + dt.timedelta(minutes=1)
                self.assertTrue(t.time() <= dt.time(16, 0) or t.time() >= dt.time(17, 0))
                per_day[session_of(t)] = per_day.get(session_of(t), 0) + 1
                self.assertTrue(c["sl0"])
            self.assertLessEqual(max(per_day.values()), 2)


if __name__ == "__main__":
    unittest.main()
