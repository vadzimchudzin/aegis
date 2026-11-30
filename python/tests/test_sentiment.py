import datetime as dt
import json
import tempfile
import unittest
from unittest import mock

from aegis_lab.sentiment import __main__ as cli
from aegis_lab.sentiment import sources
from aegis_lab.sentiment.index import build_index
from aegis_lab.sentiment.store import Store

UTC = dt.timezone.utc


def at(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


COT_ROW = {
    "report_date_as_yyyy_mm_dd": "2026-11-24T00:00:00.000",
    "open_interest_all": "373563",
    "m_money_positions_long_all": "122882",
    "m_money_positions_short_all": "21471",
    "nonrept_positions_long_all": "43019",
    "nonrept_positions_short_all": "19568",
    "prod_merc_positions_long": "12801",
    "prod_merc_positions_short": "40000",
}

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Gold jumps to record high as dollar slips</title><link>https://x/1</link><pubDate>Mon</pubDate></item>
<item><title>Gold jumps to a record high as the dollar slips</title><link>https://y/1</link></item>
<item><title>Dollar rises after hawkish Fed comments</title><link>https://x/2</link></item>
<item><title>Tech stocks close mixed</title><link>https://x/3</link></item>
</channel></rss>"""


class ParseTests(unittest.TestCase):
    def test_cot_row_becomes_positioning_numbers(self):
        [row] = sources.parse_cot([COT_ROW, {"report_date_as_yyyy_mm_dd": "bad"}])
        self.assertEqual(row["report_date"], "2026-11-24")
        self.assertEqual(row["managed_money_net"], 122882 - 21471)
        self.assertAlmostEqual(row["managed_money_net_pct_oi"], 27.147, places=3)
        self.assertAlmostEqual(row["small_traders_long_share"], 68.735, places=3)
        self.assertEqual(row["producer_net"], 12801 - 40000)

    def test_cot_release_stamp_is_the_friday_after(self):
        published = sources.cot_published_at("2026-11-24")
        self.assertEqual(published, dt.datetime(2026, 11, 27, 20, 30, tzinfo=UTC))

    def test_only_fed_decision_markets_are_kept(self):
        events = [
            {"title": "Fed rate cut by...?", "slug": "cut-by", "markets": [
                {"groupItemTitle": "January 2027 Meeting", "outcomePrices": "[\"0.03\", \"0.97\"]",
                 "endDate": "2027-01-28T00:00:00Z", "volume": "1000"},
                {"groupItemTitle": "Closed one", "closed": True, "outcomePrices": "[\"1\", \"0\"]"},
                {"groupItemTitle": "Broken", "outcomePrices": "nope"},
            ]},
            {"title": "Will Powell be charged?", "markets": [{"outcomePrices": "[\"0.1\", \"0.9\"]"}]},
        ]
        rows = sources.parse_fed_odds(events)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["yes"], 0.03)
        self.assertEqual(rows[0]["end_date"], "2027-01-28T00:00:00Z")

    def test_reprints_collapse_and_irrelevant_headlines_drop(self):
        stories = sources.parse_rss("feed", RSS)
        self.assertEqual(len(stories), 3)  # the stock story is not about gold or rates
        fresh = sources.new_stories(stories, known=set())
        self.assertEqual(len(fresh), 2)
        gold = next(s for s in fresh if s["gold_subject"])
        self.assertEqual(gold["copies"], 2)
        self.assertGreater(gold["tone"], 0)
        dollar = next(s for s in fresh if not s["gold_subject"])
        self.assertLess(dollar["tone"], 0)  # a stronger dollar and a hawkish Fed weigh on gold
        self.assertEqual(sources.new_stories(stories, known={gold["story"]}), [
            {**dollar, "copies": 1}
        ])

    def test_tone_reads_the_subject(self):
        self.assertEqual(sources.tone("Gold falls as yields climb"), -1.0)
        self.assertEqual(sources.tone("Treasury yields fall"), 1.0)
        self.assertEqual(sources.tone("Gold steady ahead of data"), 0.0)

    def test_myfxbook_outlook(self):
        body = {"error": False, "symbols": [
            {"name": "EURUSD", "longPercentage": 40, "shortPercentage": 60},
            {"name": "XAUUSD", "longPercentage": 74, "shortPercentage": 26, "longPositions": 900},
        ]}
        [row] = sources.parse_myfxbook(body)
        self.assertEqual(row["long_share"], 74)
        with self.assertRaises(ValueError):
            sources.parse_myfxbook({"error": True, "message": "Invalid session"})

    def test_retail_is_skipped_without_an_account(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(sources.fetch_retail())


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_index_never_sees_rows_recorded_after_the_moment(self):
        self.store.append("retail", [{"long_share": 60.0}], at("2026-12-01 10:00"))
        self.store.append("retail", [{"long_share": 80.0}], at("2026-12-02 10:00"))
        early = build_index(self.store, at("2026-12-01 11:00"))
        self.assertEqual(early["retail_long_share"], 60.0)
        self.assertEqual(early["crowded"], [])
        late = build_index(self.store, at("2026-12-02 10:30"))
        self.assertEqual(late["retail_long_share"], 80.0)
        self.assertEqual(late["retail_long_share_change_24h"], 20.0)
        self.assertIn("retail_crowded_long", late["crowded"])

    def test_stale_retail_reading_is_not_reported_as_current(self):
        self.store.append("retail", [{"long_share": 60.0}], at("2026-12-01 10:00"))
        row = build_index(self.store, at("2026-12-01 15:00"))
        self.assertNotIn("retail_long_share", row)
        self.assertEqual(row["retail_stale_since"], "2026-12-01T10:00:00Z")

    def test_cot_percentile_uses_only_published_reports(self):
        start = dt.date(2025, 1, 7)
        for week in range(40):
            date = (start + dt.timedelta(weeks=week)).isoformat()
            row = {"report_date": date, "managed_money_net_pct_oi": float(week), "small_traders_long_share": 60.0}
            self.store.append("cot", [row], sources.cot_published_at(date))
        last_date = (start + dt.timedelta(weeks=39)).isoformat()
        before = build_index(self.store, sources.cot_published_at(last_date) - dt.timedelta(minutes=1))
        self.assertEqual(before["cot_mm_net_pct_oi"], 38.0)
        after = build_index(self.store, sources.cot_published_at(last_date))
        self.assertEqual(after["cot_mm_net_pct_oi"], 39.0)
        self.assertEqual(after["cot_mm_net_percentile_3y"], 100.0)
        self.assertIn("funds_crowded_long", after["crowded"])

    def test_fed_odds_follow_the_nearest_open_meeting(self):
        rows = [
            {"event": "Fed rate cut by...?", "event_slug": "s", "market": "December", "yes": 0.2,
             "end_date": "2026-12-10T00:00:00Z"},
            {"event": "Fed rate cut by...?", "event_slug": "s", "market": "January", "yes": 0.4,
             "end_date": "2027-01-28T00:00:00Z"},
        ]
        self.store.append("fed_odds", rows, at("2026-12-01 10:00"))
        self.store.append("fed_odds", [{**rows[0], "yes": 0.35}], at("2026-12-02 10:00"))
        row = build_index(self.store, at("2026-12-02 11:00"))
        self.assertEqual(row["fed_next_market"], "December")
        self.assertEqual(row["fed_cut_prob_next"], 0.35)
        self.assertEqual(row["fed_cut_prob_next_change_24h"], 0.15)
        after_meeting = build_index(self.store, at("2026-12-11 00:00"))
        self.assertEqual(after_meeting["fed_next_market"], "January")

    def test_torn_last_line_is_skipped(self):
        self.store.append("news", [{"story": "a", "tone": 1.0}], at("2026-12-01 10:00"))
        path = next((self.store.root / "news").glob("*.jsonl"))
        with path.open("a") as fh:
            fh.write('{"seen_at": "2026-12-01T10:05:00Z", "sto')
        row = build_index(self.store, at("2026-12-01 12:00"))
        self.assertEqual(row["news_stories_24h"], 1)


class CollectTests(unittest.TestCase):
    def test_one_failing_source_does_not_stop_the_pass(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(sources, "fetch_cot", side_effect=OSError("down")), \
                mock.patch.object(sources, "fetch_fed_odds", return_value=[]), \
                mock.patch.object(sources, "fetch_news", return_value=(sources.parse_rss("f", RSS), {"g": "403"})), \
                mock.patch.object(sources, "fetch_retail", return_value=None):
            store = Store(tmp)
            report = cli.collect(store)
            self.assertIn("cot", report["errors"])
            self.assertEqual(report["errors"]["news:g"], "403")
            self.assertEqual(report["saved"]["news"], 2)
            # The same headlines on the next pass are not recorded twice.
            again = cli.collect(store)
            self.assertEqual(again["saved"]["news"], 0)
            index_rows = list(store.read("index"))
            self.assertEqual(len(index_rows), 2)
            json.dumps(index_rows)

    def test_loop_floor(self):
        with self.assertRaises(SystemExit):
            cli.main(["collect", "--loop", "60", "--out", tempfile.gettempdir()])


if __name__ == "__main__":
    unittest.main()
