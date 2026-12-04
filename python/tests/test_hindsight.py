import io
import json
import tempfile
import unittest

from aegis_lab.agents.hindsight import Hindsight, day_text, trade_text
from aegis_lab.agents.memory import Memory
from aegis_lab.agents.operator import Operator


class FakeServer:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, req, timeout=None):
        if self.fail:
            raise OSError("connection refused")
        body = json.loads(req.data)
        self.calls.append((req.full_url, body, req.headers.get("Authorization")))
        if req.full_url.endswith("/memories/recall"):
            out = {"results": [{"text": "ny_orb15 терял в дни CPI", "occurred_start": "2026-03-12T00:00:00"}]}
        elif req.full_url.endswith("/reflect"):
            out = {"text": "В марте ny_orb15 терял на новостях."}
        else:
            out = {"success": True}
        return io.BytesIO(json.dumps(out).encode())


TRADE = {"id": "t1", "sleeve": "ny_orb15", "side": 1, "lots": 0.4, "opened": "2026-03-12T13:46:00",
         "closed": "2026-03-12T15:10:00", "entry": 2160.5, "exit": 2154.5, "sl0": 2154.5, "why": "stop", "pnl": -240.0}


class HindsightTest(unittest.TestCase):
    def test_retain_recall_reflect_paths_and_auth(self):
        srv = FakeServer()
        h = Hindsight("http://hs:8888/", "aegis gold", "k1", opener=srv, background=False, log=lambda x: None)
        h.retain("text", context="c", tags=["trade"], document_id="d1")
        self.assertEqual(srv.calls[0][0], "http://hs:8888/v1/default/banks/aegis%20gold/memories")
        self.assertEqual(srv.calls[0][1]["items"][0], {"content": "text", "context": "c", "tags": ["trade"], "document_id": "d1"})
        self.assertEqual(srv.calls[0][2], "Bearer k1")
        self.assertIn("ny_orb15 терял в дни CPI", h.recall("почему ny_orb15", tags=["strategy:ny_orb15"]))
        self.assertTrue(srv.calls[1][0].endswith("/memories/recall"))
        self.assertEqual(h.reflect("март"), "В марте ny_orb15 терял на новостях.")
        self.assertEqual(h.view()["retained"], 1)

    def test_dead_server_never_raises(self):
        h = Hindsight("http://hs:1", opener=FakeServer(fail=True), background=False, log=lambda x: None)
        h.retain("x")
        self.assertEqual(h.recall("q"), "")
        self.assertEqual(h.reflect("q"), "")
        self.assertFalse(h.view()["ok"])

    def test_memory_sends_new_trades_once(self):
        srv = FakeServer()
        with tempfile.TemporaryDirectory() as d:
            m = Memory(d)
            m.mind = Hindsight("http://hs", opener=srv, background=False, log=lambda x: None)
            m.observe({"trades": [TRADE]})
            m.observe({"trades": [TRADE]})
        items = [c[1]["items"][0] for c in srv.calls]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["document_id"], "trade-t1")
        self.assertIn("strategy:ny_orb15", items[0]["tags"])
        self.assertIn("-240.00", items[0]["content"])

    def test_operator_recall_command_and_context(self):
        srv = FakeServer()
        with tempfile.TemporaryDirectory() as d:
            op = Operator(f"{d}/s.json", f"{d}/c.json", [1], None, None, log=lambda x: None)
            self.assertIn("не подключена", op.handle(1, "/recall март"))
            op.mind = Hindsight("http://hs", opener=srv, background=False, log=lambda x: None)
            self.assertEqual(op.handle(1, "/recall март"), "В марте ny_orb15 терял на новостях.")
            seen = []
            op.chat = lambda msgs: seen.append(msgs[0]["content"]) or '{"command": null, "reply": "ок"}'
            self.assertEqual(op.handle(1, "почему ny_orb15 теряет?"), "ок")
            self.assertIn("ny_orb15 терял в дни CPI", seen[0])

    def test_texts(self):
        self.assertIn("шорт", trade_text(dict(TRADE, side=-1)))
        self.assertIn("2026-03-12", day_text({"day": "2026-03-12", "day_pct": -0.5, "trades": 1, "pnl": -240, "events": ["e"]}))


if __name__ == "__main__":
    unittest.main()
