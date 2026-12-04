"""Long-term agent memory on a Hindsight server (https://github.com/hindsightai/hindsight).

Optional. The local trade memory (memory.py) stays the source of truth for statistics; Hindsight
keeps what the agents learn over months as text they can search by meaning:

    retain   finished trades, closed days, research verdicts, repair diagnoses
    recall   before the operator answers a free-text question, before research asks the model for
             variants, before the repair agent diagnoses a fault

Writes go through a background queue so a slow or dead server never delays the agents. Reads
have a short timeout and return "" on any error. Nothing here touches the account.

Config in agents.json:  "hindsight": {"url": "http://127.0.0.1:8888", "bank": "aegis", "api_key": ""}
Standard library only, so the packaged app needs no extra dependency.
"""
from __future__ import annotations

import json
import queue
import threading
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional


class Hindsight:
    def __init__(self, url: str, bank: str = "aegis", api_key: str = "", timeout: float = 8.0,
                 log: Callable[[str], None] = print, opener=None, background: bool = True):
        self.base = url.rstrip("/")
        self.bank = bank or "aegis"
        self.key = api_key or ""
        self.timeout = timeout
        self.log = log
        self._open = opener or urllib.request.urlopen
        self.ok: Optional[bool] = None  # last call worked; None until the first call
        self.error = ""
        self.retained = 0
        self._q: "queue.Queue[dict]" = queue.Queue(maxsize=500)
        self._background = background
        if background:
            threading.Thread(target=self._writer, daemon=True).start()

    # ------------------------------------------------------------------ transport
    def _path(self, tail: str) -> str:
        return f"{self.base}/v1/default/banks/{urllib.parse.quote(self.bank, safe='')}/{tail}"

    def _post(self, tail: str, body: dict, timeout: Optional[float] = None) -> dict:
        req = urllib.request.Request(self._path(tail), data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     method="POST", headers={"Content-Type": "application/json"})
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        try:
            with self._open(req, timeout=timeout or self.timeout) as r:
                raw = r.read()
            self.ok, self.error = True, ""
            return json.loads(raw or b"{}")
        except Exception as e:
            if self.ok is not False:
                self.log(f"hindsight: {type(e).__name__}: {e}"[:300])
            self.ok, self.error = False, f"{type(e).__name__}: {e}"[:200]
            raise

    # ------------------------------------------------------------------ writes
    def retain(self, content: str, context: str = "", tags: Optional[List[str]] = None,
               timestamp: Optional[str] = None, document_id: Optional[str] = None, metadata: Optional[Dict[str, str]] = None):
        """Queue one memory. Returns at once; drops it (with a log line) if the queue is full."""
        item = {"content": content[:8000]}
        if context:
            item["context"] = context
        if tags:
            item["tags"] = list(tags)
        if timestamp:
            item["timestamp"] = timestamp
        if document_id:
            item["document_id"] = document_id
        if metadata:
            item["metadata"] = {k: str(v) for k, v in metadata.items()}
        if not self._background:
            self._send([item])
            return
        try:
            self._q.put_nowait(item)
        except queue.Full:
            self.log("hindsight: queue full, memory dropped")

    def _send(self, items: List[dict]):
        try:
            self._post("memories", {"items": items, "async": True}, timeout=max(self.timeout, 20))
            self.retained += len(items)
        except Exception:
            pass

    def _writer(self):
        while True:
            batch = [self._q.get()]
            while len(batch) < 20:
                try:
                    batch.append(self._q.get_nowait())
                except queue.Empty:
                    break
            self._send(batch)

    # ------------------------------------------------------------------ reads
    def recall(self, query: str, tags: Optional[List[str]] = None, max_tokens: int = 1500, limit: int = 8) -> str:
        """Memories related to the query as short lines, or "" when there are none or the server fails."""
        body = {"query": query[:2000], "max_tokens": max_tokens}
        if tags:
            body["tags"], body["tags_match"] = list(tags), "any"
        try:
            r = self._post("memories/recall", body)
        except Exception:
            return ""
        out = []
        for x in (r.get("results") or [])[:limit]:
            t = (x.get("text") or "").strip()
            if t:
                when = (x.get("occurred_start") or x.get("mentioned_at") or "")[:10]
                out.append(f"- {when + ': ' if when else ''}{t}")
        return "\n".join(out)

    def reflect(self, query: str, context: str = "", max_tokens: int = 1200) -> str:
        """An answer the server writes from the whole bank (it uses its own model), or "" on failure."""
        body = {"query": query[:2000], "max_tokens": max_tokens}
        if context:
            body["context"] = context[:4000]
        try:
            return (self._post("reflect", body, timeout=max(self.timeout, 60)).get("text") or "").strip()
        except Exception:
            return ""

    def view(self) -> dict:
        return {"ok": self.ok, "error": self.error, "retained": self.retained, "queued": self._q.qsize(), "bank": self.bank}


def from_config(cfg: Optional[dict], log=print) -> Optional[Hindsight]:
    if not cfg or not cfg.get("url"):
        return None
    return Hindsight(cfg["url"], cfg.get("bank") or "aegis", cfg.get("api_key") or "", log=log)


# ---------------------------------------------------------------------- what gets remembered
def trade_text(t: dict) -> str:
    side = "лонг" if (t.get("side") or 0) > 0 else "шорт"
    mood = t.get("mood")
    mood_txt = ""
    if isinstance(mood, dict) and mood:
        mood_txt = " Настроение толпы при закрытии: " + ", ".join(f"{k}={v}" for k, v in list(mood.items())[:6]) + "."
    return (f"Сделка стратегии {t.get('sleeve')}: {side} {t.get('lots')} лота, открыта {t.get('opened')}, "
            f"закрыта {t.get('closed')}, вход {t.get('entry')}, выход {t.get('exit')}, стоп {t.get('sl0') or t.get('sl')}, "
            f"причина выхода {t.get('why')}, результат {float(t.get('pnl') or 0):+.2f} USD.{mood_txt}")


def day_text(d: dict) -> str:
    ev = "; ".join((d.get("events") or [])[-12:])
    return (f"Торговый день {d.get('day')}: {d.get('day_pct', 0):+.2f}%, сделок {d.get('trades', 0)}, "
            f"итог {d.get('pnl', 0):+.2f} USD, просадка {d.get('dd_pct', 0)}%"
            f"{', остановка: ' + d['halted'] if d.get('halted') else ''}. События: {ev or 'нет'}.")
