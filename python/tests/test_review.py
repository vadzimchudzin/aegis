import datetime as dt
import json
import pathlib
import tempfile
import unittest

from aegis_lab.agents.lab import Lab
from aegis_lab.agents.memory import Memory
from aegis_lab.agents.operator import Operator
from aegis_lab.agents.review import Reviewer, analyze, describe, findings, proposals

ROOT = pathlib.Path(__file__).resolve().parents[2]
ORB = json.loads((ROOT / "strategies" / "ny_orb15.json").read_text())


def trade(i, day, side, r):
    """A 1:1 stop trade on a given NY date: r=+2 wins two stops, r=-1 loses one."""
    opened = dt.datetime.combine(day, dt.time(9, 46))
    entry, stop = 2000.0, 2000.0 - 5 * side
    ex = entry + r * 5 * side
    return {"id": f"t{i}", "sleeve": "ny_orb15", "side": side, "lots": 1.0, "opened": opened.isoformat(),
            "closed": (opened + dt.timedelta(hours=1)).isoformat(), "entry": entry, "exit": ex, "sl0": stop,
            "why": "target" if r > 0 else "stop", "pnl": round(r * 100, 2)}


def book():
    """Six weeks: Friday loses every time, other days mostly win."""
    out, i = [], 0
    d0 = dt.date(2026, 9, 7)  # Monday
    for w in range(8):
        for k in range(5):
            day = d0 + dt.timedelta(days=7 * w + k)
            i += 1
            out.append(trade(i, day, 1 if i % 2 else -1, -1.0 if k == 4 else (2.0 if (i + w) % 3 else -1.0)))
    return out


class ReviewTest(unittest.TestCase):
    def test_friday_found_and_dropped(self):
        f = findings(book())
        fri = [x for x in f if x["kind"] == "weekday" and x["key"] == "fri"]
        self.assertEqual(len(fri), 1)
        self.assertEqual(fri[0]["tone"], "down")
        p = proposals(f, {"ny_orb15": ORB})
        drop = [x for x in p if x["id"] == "ny_orb15:weekday:fri"][0]
        self.assertNotIn("fri", drop["spec"]["days"])
        self.assertEqual(drop["spec"]["sizing"], ORB["sizing"])
        self.assertIn("пятница", drop["change"])

    def test_thin_memory_gives_no_findings(self):
        self.assertEqual(findings(book()[:8]), [])

    def test_model_edits_keep_size_and_bad_ones_drop(self):
        bad = dict(ORB, sizing={"risk_pct": 5}, target={"r": 3.0})
        broken = {"name": "ny_orb15", "entry": {"type": "nope"}}
        chat = lambda msgs: json.dumps({"conclusions": "Пятница убыточна.", "edits": [
            {"strategy": "ny_orb15", "why": "цель дальше", "spec": bad}, {"strategy": "ny_orb15", "spec": broken}]})
        r = analyze(book(), {"ny_orb15": ORB}, chat=chat)
        self.assertEqual(r["conclusions"], "Пятница убыточна.")
        model = [p for p in r["proposals"] if p["source"] == "модель"]
        self.assertEqual(len(model), 1)
        self.assertEqual(model[0]["spec"]["sizing"], ORB["sizing"])
        self.assertIn("Предложение", describe(r))

    def test_reviewer_writes_file_and_feeds_lab(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "strategies").mkdir()
            (d / "strategies" / "ny_orb15.json").write_text(json.dumps(ORB))
            m = Memory(d / "mem")
            m.observe({"trades": book()})
            sent = []
            rv = Reviewer(m, d / "strategies", notify=sent.append, log=lambda x: None)
            rv.start(wait=True)
            self.assertTrue((d / "mem" / "review.json").exists())
            self.assertIn("Анализ памяти", sent[0])
            v = rv.view()
            self.assertFalse(v["busy"])
            self.assertTrue(any(p["id"] == "ny_orb15:weekday:fri" for p in v["proposals"]))
            extra = rv.proposals_for(["ny_orb15:weekday:fri"])
            self.assertEqual(list(extra), ["ny_orb15"])

            seen = {}

            def fake_research(spec, bars, **kw):
                seen.update(kw)
                return {"strategy": spec["name"], "passed": False, "variants": [], "pick": "база", "candidate": None,
                        "checks": {}, "walk_forward": {"rows": [], "wf_total": 0, "base_total": 0, "wf_positive_years": 0},
                        "bars": ["2020-01-01", "2026-01-01"], "expect": {}, "base_expect": {}}

            (d / "bars.csv").write_text("x")
            lab = Lab({"strategies_dir": d / "strategies", "shadow_dir": d / "shadow", "bars": str(d / "bars.csv")},
                      d / "mem", notify=lambda s: None, restart=lambda s: None, memory=m, log=lambda x: None,
                      run_research=fake_research, load_bars=lambda p: [])
            lab.start(["ny_orb15"], why="по анализу памяти", extra=extra)
            lab.job.join()
            self.assertEqual(seen["extra_variants"][0][1]["days"], ["mon", "tue", "wed", "thu", "sat", "sun"])

            op = Operator(d / "s.json", d / "c.json", [1], m, None, log=lambda x: None)
            self.assertIn("не настроен", op.handle(1, "/review"))
            op.review = rv
            self.assertIn("Анализ памяти", op.handle(1, "/review last"))


if __name__ == "__main__":
    unittest.main()
