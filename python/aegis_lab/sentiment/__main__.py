"""Command line: collect, index, backfill-cot. See the package docstring."""

from __future__ import annotations

import argparse
import json
import sys
import time

from . import sources
from .index import build_index
from .store import Store, utc_now


def collect(store: Store) -> dict:
    """One pass over every source. A failing source is reported and skipped, never fatal."""
    report: dict = {"seen_at": None, "saved": {}, "errors": {}}
    seen_at = utc_now()
    report["seen_at"] = seen_at.isoformat()

    def run(name, fn):
        try:
            return fn()
        except Exception as error:
            report["errors"][name] = f"{type(error).__name__}: {error}"[:300]
            return None

    cot = run("cot", sources.fetch_cot)
    if cot:
        known = store.seen_keys("cot", "report_date")
        fresh = [r for r in cot if r["report_date"] not in known]
        report["saved"]["cot"] = store.append("cot", fresh, seen_at)

    odds = run("fed_odds", sources.fetch_fed_odds)
    if odds:
        report["saved"]["fed_odds"] = store.append("fed_odds", odds, seen_at)

    news = run("news", sources.fetch_news)
    if news:
        stories, feed_errors = news
        report["errors"].update({f"news:{k}": v for k, v in feed_errors.items()})
        fresh = sources.new_stories(stories, store.seen_keys("news", "story"))
        report["saved"]["news"] = store.append("news", fresh, seen_at)

    retail = run("retail", sources.fetch_retail)
    if retail is None and "retail" not in report["errors"]:
        report["skipped"] = ["retail: set MYFXBOOK_EMAIL and MYFXBOOK_PASSWORD to record it"]
    elif retail:
        report["saved"]["retail"] = store.append("retail", retail, seen_at)

    index = build_index(store, seen_at)
    store.append("index", [index], seen_at)
    report["index"] = index
    return report


def backfill_cot(store: Store, since: str) -> int:
    """History of weekly reports, each stamped with its public release time, not with today."""
    known = store.seen_keys("cot", "report_date")
    rows = [r for r in sources.fetch_cot(since=since, limit=5000) if r["report_date"] not in known]
    saved = 0
    for row in rows:
        saved += store.append("cot", [{**row, "backfilled": True}], sources.cot_published_at(row["report_date"]))
    return saved


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252; logs carry Cyrillic and emoji
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python -m aegis_lab.sentiment")
    parser.add_argument("command", choices=["collect", "index", "backfill-cot"])
    parser.add_argument("--out", default="data/sentiment", help="record folder")
    parser.add_argument("--loop", type=int, default=0, help="collect every N seconds (min 300)")
    parser.add_argument("--since", default="2010-01-01", help="backfill-cot start date")
    args = parser.parse_args(argv)
    store = Store(args.out)

    if args.command == "index":
        print(json.dumps(build_index(store, utc_now()), ensure_ascii=False, indent=2))
        return 0
    if args.command == "backfill-cot":
        print(json.dumps({"saved": backfill_cot(store, args.since)}))
        return 0
    if args.loop and args.loop < 300:
        parser.error("--loop must be at least 300 seconds; the sources update slower than that")
    while True:
        print(json.dumps(collect(store), ensure_ascii=False), flush=True)
        if not args.loop:
            return 0
        time.sleep(args.loop)


if __name__ == "__main__":
    sys.exit(main())
