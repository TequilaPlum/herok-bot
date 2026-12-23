"""Read-only operating counters. Never print conversation text, session IDs or receipts."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .dream_layers.store import inspect_dream_status
from .dreams import discover_assistant_profiles

_USAGE = re.compile(r'API call #\d+: .*?in=(\d+).*?latency=([\d.]+)s(?: cache=(\d+)/\d+)?')
_EVENTS = {
    "splice": "prepared compaction: splice hit",
    "deferred": "prepared compaction: deferred low-yield",
    "prepared": "prepared compaction: pass completed",
    "prepare_error": "prepared compaction: pass failed",
    "inbox_routed": "routed notification to personal inbox",
    "silent_routed": "suppressed no-change notification",
    "context_notes": "personal_context profile=",
}


def profile_counts(home: Path, since: float, tz: ZoneInfo) -> dict:
    totals = Counter()
    latency = []
    log = home / "logs" / "agent.log"
    if not log.is_file() or log.is_symlink() or log.parent.is_symlink():
        return {"log_available": False}
    with log.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                stamp = datetime.fromisoformat(line[:19]).replace(tzinfo=tz)
            except ValueError:
                continue
            if stamp.timestamp() < since:
                continue
            if usage := _USAGE.search(line):
                latency.append(float(usage[2]))
                totals["model_calls"] += 1
                if usage[3] is not None:
                    totals["inputs_with_cache_report"] += int(usage[1])
                    totals["cached"] += int(usage[3])
            for key, needle in _EVENTS.items():
                if needle in line:
                    totals[key] += 1
    latency.sort()
    return {**totals, "log_available": True,
            "model_p50_s": latency[(len(latency) - 1) // 2] if latency else None,
            "model_p95_s": latency[int(.95 * (len(latency) - 1))] if latency else None}


def report(root: Path, hours: int) -> dict:
    start = time.time() - 3600 * hours
    roles = discover_assistant_profiles(root)
    result = {name: {**profile_counts(home, start, ZoneInfo("Asia/Hong_Kong")),
                     "dream_counts": inspect_dream_status(home, name)["counts"]}
              for name, home in roles.items()}
    counts = {}
    path = root / "personal-data/center.sqlite3"
    if roles and path.is_file() and not path.is_symlink():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for table in ("items", "outbox"):
                counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    return {"hours": hours, "profiles": result, "inbox_rows": counts,
            "scope": "current agent.log; all model calls including cron and reviews, not human-turn latency"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--hours", type=int, default=24)
    args = parser.parse_args()
    print(json.dumps(report(args.root, args.hours), sort_keys=True))
