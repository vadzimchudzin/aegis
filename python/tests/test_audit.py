import json
import pathlib
import tempfile
import unittest

from aegis_lab.live import audit


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.p = pathlib.Path(tempfile.mkdtemp()) / "j.jsonl"
        j = audit.Journal(self.p)
        j.write("2026-12-04T09:31", "fill", "ny_orb15: long", sleeve="ny_orb15", side=1, price=2010.5)
        j.write("2026-12-04T10:02", "exit", "ny_orb15: target", sleeve="ny_orb15", pnl=312.4)
        audit.Journal(self.p).write("2026-12-04T11:00", "skip", "news NFP")  # reopened: chain continues

    def test_intact_chain_verifies(self):
        ok, bad, msg = audit.verify(audit.read(self.p))
        self.assertTrue(ok, msg)
        self.assertIn("3 записей", msg)

    def test_edited_line_is_found(self):
        lines = self.p.read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[1]); rec["pnl"] = 9999
        lines[1] = json.dumps(rec)
        self.p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        ok, bad, msg = audit.verify(audit.read(self.p))
        self.assertFalse(ok)
        self.assertEqual(bad, 2)

    def test_removed_line_is_found(self):
        lines = self.p.read_text(encoding="utf-8").splitlines()
        del lines[1]
        self.p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(audit.verify(audit.read(self.p))[0])

    def test_corrupt_journal_cannot_be_extended(self):
        lines = self.p.read_text(encoding="utf-8").splitlines()
        rec = json.loads(lines[0]); rec["text"] = "edited"
        lines[0] = json.dumps(rec)
        self.p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not appendable"):
            audit.Journal(self.p)

    def test_csv_and_json_export(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.assertEqual(audit.main([str(self.p), "--csv", str(d / "a.csv"), "--json", str(d / "a.json")]), 0)
        self.assertIn("ny_orb15", (d / "a.csv").read_text(encoding="utf-8-sig"))
        self.assertTrue(json.loads((d / "a.json").read_text(encoding="utf-8"))["verified"])


    def test_trader_writes_every_decision(self):
        import datetime as dt
        from aegis_lab.live.broker import PaperBroker
        from aegis_lab.live.engine import RiskLimits, RiskManager, RiskState, Trader
        p = pathlib.Path(tempfile.mkdtemp()) / "t.jsonl"
        tr = Trader(PaperBroker(10_000), [], RiskManager(RiskLimits(), RiskState()), log=lambda s: None)
        tr.journal = audit.Journal(p)
        now = dt.datetime(2026, 12, 4, 9, 31)
        tr._say(now, "asia: close long (time)", {"kind": "close", "sleeve": "asia", "price": 2001.0, "reason": "time"})
        tr._say(now, "quiet hours over")
        recs = audit.read(p)
        self.assertEqual([r["kind"] for r in recs], ["close", "event"])
        self.assertEqual(recs[0]["reason"], "time")
        self.assertTrue(audit.verify(recs)[0])


if __name__ == "__main__":
    unittest.main()
