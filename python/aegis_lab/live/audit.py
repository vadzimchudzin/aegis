"""Tamper-evident journal of every decision the trader makes.

Each line is JSON with the hash of the line before it, so changing, removing or reordering any
past line breaks the chain from that point on, and `verify` says where. This is the evidence a
buyer can check: the demo's decisions were written at the time and not edited afterwards.
Export to CSV / JSON for a spreadsheet or an auditor.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import pathlib
from typing import Iterable, List, Optional, Tuple

GENESIS = "0" * 64


def _digest(prev: str, body: dict) -> str:
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256((prev + raw).encode("utf-8")).hexdigest()


class Journal:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.prev, self.n = GENESIS, 0
        if self.path.exists():
            records = read(self.path)
            ok, bad, message = verify(records)
            if not ok:
                raise ValueError(f"journal is not appendable: {message} (line {bad})")
            if records:
                self.prev, self.n = records[-1]["hash"], records[-1]["n"]

    def write(self, t: str, kind: str, text: str, **data) -> dict:
        body = {"n": self.n + 1, "t": t, "kind": kind, "text": text,
                **{k: v for k, v in data.items() if v is not None}}
        rec = dict(body, prev=self.prev, hash=_digest(self.prev, body))
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            f.flush()
        self.prev, self.n = rec["hash"], rec["n"]
        return rec


def read(path) -> List[dict]:
    p = pathlib.Path(path)
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def verify(records: Iterable[dict]) -> Tuple[bool, Optional[int], str]:
    """(ok, first bad line number, message)."""
    prev, i = GENESIS, 0
    for i, rec in enumerate(records, 1):
        body = {k: v for k, v in rec.items() if k not in ("prev", "hash")}
        if rec.get("prev") != prev or rec.get("n") != i:
            return False, i, f"строка {i}: цепочка прервана (удалена или переставлена запись)"
        if _digest(prev, body) != rec.get("hash"):
            return False, i, f"строка {i}: запись изменена после записи"
        prev = rec["hash"]
    return True, None, f"цепочка цела: {i} записей"


def to_csv(records: Iterable[dict]) -> str:
    cols = ["n", "t", "kind", "sleeve", "side", "price", "sl", "tp", "lots", "pnl", "reason", "text", "hash"]
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in records:
        w.writerow(r)
    return out.getvalue()


def main(argv=None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m aegis_lab.live.audit", description="check or export the decision journal")
    ap.add_argument("journal")
    ap.add_argument("--csv", help="write the journal as CSV here")
    ap.add_argument("--json", help="write the journal as one JSON array here")
    a = ap.parse_args(argv)
    recs = read(a.journal)
    ok, _, msg = verify(recs)
    print(msg)
    if a.csv:
        pathlib.Path(a.csv).write_text(to_csv(recs), encoding="utf-8-sig")
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps({"verified": ok, "message": msg, "records": recs},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
