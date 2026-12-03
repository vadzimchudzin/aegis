import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aegis_lab.bridges.mt5_bridge import Bridge, BridgeError, ny_offset_hours  # noqa: E402


class NyOffsetTest(unittest.TestCase):
    def test_us_daylight_saving_boundaries(self):
        u = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731
        self.assertEqual(ny_offset_hours(u(2026, 1, 15, 12)), -5)
        self.assertEqual(ny_offset_hours(u(2026, 7, 1, 12)), -4)
        self.assertEqual(ny_offset_hours(u(2026, 3, 8, 6, 59)), -5)   # 01:59 EST
        self.assertEqual(ny_offset_hours(u(2026, 3, 8, 7, 0)), -4)    # 03:00 EDT
        self.assertEqual(ny_offset_hours(u(2026, 11, 1, 5, 59)), -4)  # 01:59 EDT
        self.assertEqual(ny_offset_hours(u(2026, 11, 1, 6, 0)), -5)   # 01:00 EST


class SpreadProfileTest(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge()
        self.bridge.symbol = "XAUUSD"
        self.mt5 = mock.Mock(COPY_TICKS_ALL=0)
        self.mt5.terminal_info.return_value = SimpleNamespace(connected=True)
        self.mt5.symbol_info.return_value = SimpleNamespace(point=0.01)
        self.bridge._mt5 = self.mt5

    def ticks(self, symbol, start, end, flags):
        # Spread depends on the New York minute of the request: 18:05 is wide, the rest narrow.
        utc = start - timedelta(seconds=self.bridge.offset)
        ny = utc + timedelta(hours=ny_offset_hours(utc))
        wide = (ny.hour, ny.minute) == (18, 5)
        s = 0.80 if wide else 0.12
        return [{"bid": 4000.0, "ask": 4000.0 + s}, {"bid": 4000.0, "ask": 4000.0 + s},
                {"bid": 0.0, "ask": 1.0}]

    def test_profile_reads_each_minute_in_new_york_time(self):
        for offset in (0, 7 * 3600):
            with self.subTest(offset=offset):
                self.bridge.offset = offset
                self.mt5.copy_ticks_range.side_effect = self.ticks
                rep = self.bridge.spread_profile({"days": 5, "minutes": ["18:05", "18:30", "02:00"]})
                rows = {r["ny"]: r for r in rep["rows"]}
                self.assertEqual(rep["weekdays"], 5)
                self.assertEqual(rows["18:05"]["days"], 5)
                self.assertAlmostEqual(rows["18:05"]["median"], 0.80)
                self.assertAlmostEqual(rows["18:30"]["median"], 0.12)
                self.assertAlmostEqual(rows["02:00"]["p90"], 0.12)
                first = self.mt5.copy_ticks_range.call_args_list[0].args
                self.assertEqual(first[2] - first[1], timedelta(seconds=60))

    def test_missing_minutes_and_bad_input(self):
        self.mt5.copy_ticks_range.return_value = None
        rep = self.bridge.spread_profile({"days": 2, "minutes": ["10:00"]})
        self.assertEqual(rep["rows"][0]["days"], 0)
        self.assertIsNone(rep["rows"][0]["median"])
        for bad in ({"days": 0}, {"days": True}, {"minutes": ["25:00"]}, {"minutes": []}):
            with self.assertRaises(BridgeError):
                self.bridge.spread_profile(bad)


class SpreadLogTest(unittest.TestCase):
    def test_one_sample_a_minute(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"AEGIS_SPREAD_LOG_DIR": tmp}):
            b = Bridge()
            b.symbol = "XAUUSD"
            now = int(time.time() * 1000)
            for dt in (0, 10_000, 61_000):
                b._log_spread({"time_ms": now + dt, "bid": 4000.0, "ask": 4000.25})
            files = list(Path(tmp).glob("XAUUSD-*.csv"))
            self.assertEqual(len(files), 1)
            lines = files[0].read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "utc,ny,bid,ask,spread")
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[1].endswith(",0.25000"))


if __name__ == "__main__":
    unittest.main()
