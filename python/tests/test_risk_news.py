import datetime as dt
import pathlib
import tempfile
import unittest

from aegis_lab.live.engine import RiskLimits, RiskManager, RiskState, friday_close, in_quiet, load_news, news_near, parse_quiet

ROOT = pathlib.Path(__file__).resolve().parents[2]


class WeeklyMonthlyTest(unittest.TestCase):
    def test_weekly_limit_halts_until_next_week(self):
        r = RiskManager(RiskLimits(daily_loss_pct=50, weekly_loss_pct=4), RiskState())
        mon = dt.datetime(2026, 11, 30, 10, 0)  # Monday
        self.assertIsNone(r.update(mon, 10_000))
        self.assertIsNone(r.update(mon + dt.timedelta(days=1), 9_800))
        self.assertIn("weekly", r.update(mon + dt.timedelta(days=2), 9_550))
        self.assertEqual(r.st.halted, "week")
        self.assertIsNotNone(r.entry_block(0.3))
        r.update(mon + dt.timedelta(days=3), 9_600)
        self.assertEqual(r.st.halted, "week")
        r.update(mon + dt.timedelta(days=7), 9_600)  # next Monday
        self.assertEqual(r.st.halted, "")

    def test_monthly_limit_and_off_by_default(self):
        r = RiskManager(RiskLimits(daily_loss_pct=50), RiskState())
        t = dt.datetime(2026, 11, 2, 10, 0)
        r.update(t, 10_000)
        self.assertIsNone(r.update(t + dt.timedelta(days=10), 8_500))  # no limits set
        r = RiskManager(RiskLimits(daily_loss_pct=50, monthly_loss_pct=6), RiskState())
        r.update(t, 10_000)
        self.assertIn("monthly", r.update(t + dt.timedelta(days=10), 9_350))
        r.update(dt.datetime(2026, 12, 1, 10, 0), 9_350)
        self.assertEqual(r.st.halted, "")


class NewsTest(unittest.TestCase):
    def test_window_around_event(self):
        news = [(dt.datetime(2026, 12, 4, 8, 30), "NFP")]
        self.assertIsNone(news_near(dt.datetime(2026, 12, 4, 8, 10), news, 15, 15))
        self.assertEqual(news_near(dt.datetime(2026, 12, 4, 8, 20), news, 15, 15), "NFP 08:30")
        self.assertIsNotNone(news_near(dt.datetime(2026, 12, 4, 8, 45), news, 15, 15))
        self.assertIsNone(news_near(dt.datetime(2026, 12, 4, 8, 46), news, 15, 15))

    def test_real_calendar_has_top_events_in_new_york_time(self):
        news = load_news(ROOT / "crates/aegis-core/data/calendar.csv")
        self.assertGreater(len(news), 50)
        nfp = [t for t, n in news if n == "NFP"]
        self.assertTrue(all(t.hour == 8 and t.minute == 30 for t in nfp))
        self.assertEqual(load_news(pathlib.Path(tempfile.mkdtemp()) / "none.csv"), [])


class ScheduleTest(unittest.TestCase):
    def test_weekday_windows(self):
        q = parse_quiet("пт 12:00-13:00, пн+ср 08:25-08:35, пн-чт 23:00-01:00")
        fri, mon, tue, wed, thu = (dt.datetime(2026, 12, d, 12, 30) for d in (4, 7, 8, 9, 10))
        self.assertTrue(in_quiet(fri, q))
        self.assertFalse(in_quiet(thu, q))
        self.assertTrue(in_quiet(mon.replace(hour=8, minute=30), q))
        self.assertFalse(in_quiet(tue.replace(hour=8, minute=30), q))
        self.assertTrue(in_quiet(wed.replace(hour=8, minute=30), q))
        # a window that crosses midnight belongs to the day it starts on
        self.assertTrue(in_quiet(dt.datetime(2026, 12, 11, 0, 30), q))   # Fri 00:30, started Thu
        self.assertFalse(in_quiet(dt.datetime(2026, 12, 12, 0, 30), q))  # Sat 00:30, Fri not listed
        self.assertFalse(in_quiet(dt.datetime(2026, 12, 4, 23, 30), q))  # Fri 23:30

    def test_dates_and_holidays(self):
        q = parse_quiet("2026-12-26, праздники")
        self.assertTrue(in_quiet(dt.datetime(2026, 12, 26, 9, 0), q))
        self.assertTrue(in_quiet(dt.datetime(2027, 12, 25, 9, 0), q))
        self.assertTrue(in_quiet(dt.datetime(2027, 1, 1, 3, 0), q))
        self.assertFalse(in_quiet(dt.datetime(2026, 12, 28, 9, 0), q))
        with self.assertRaises(ValueError):
            parse_quiet("xx 12:00-13:00")

    def test_friday_close_before_weekend(self):
        q = friday_close("16:30")
        self.assertTrue(in_quiet(dt.datetime(2026, 12, 4, 16, 45), q))
        self.assertFalse(in_quiet(dt.datetime(2026, 12, 4, 16, 15), q))
        self.assertFalse(in_quiet(dt.datetime(2026, 12, 3, 16, 45), q))
        self.assertEqual(friday_close(""), [])
        with self.assertRaises(ValueError):
            friday_close("18:00")


if __name__ == "__main__":
    unittest.main()
