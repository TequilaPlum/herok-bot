"""Notification history, preferences and routine receipts live in one transaction domain."""

import json
from datetime import timedelta
from typing import TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..redact import clean, safe_labels
from ..storage import Database, choice, encode, instant, labels, record, stamp


class Settings(TypedDict):
    start_hour: int
    end_hour: int
    timezone: str
    snooze_until: str | None
    muted_topics: list[str]
    muted_bots: list[str]


DEFAULTS: Settings = {
    "start_hour": 22,
    "end_hour": 8,
    "timezone": "Asia/Shanghai",
    "snooze_until": None,
    "muted_topics": [],
    "muted_bots": [],
}


class Center(Database):
    filename = "center.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY, settings TEXT);
    CREATE TABLE IF NOT EXISTS inbox (
        id INTEGER PRIMARY KEY, source TEXT, bot TEXT, title TEXT, body TEXT, tags TEXT,
        route TEXT, reason TEXT, fingerprint TEXT, created_at TEXT, read_at TEXT, dismissed_at TEXT,
        push_status TEXT, event_id INTEGER);
    CREATE INDEX IF NOT EXISTS dedup ON inbox(fingerprint,created_at);
    CREATE TABLE IF NOT EXISTS audit (
        id INTEGER PRIMARY KEY, bot TEXT, fingerprint TEXT, reason TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS routines (
        id INTEGER PRIMARY KEY, bot TEXT, title TEXT, schedule TEXT, enabled INTEGER,
        last_run_at TEXT, last_result TEXT, UNIQUE(bot,title));
    CREATE TABLE IF NOT EXISTS subscriptions (
        endpoint TEXT PRIMARY KEY, keys TEXT NOT NULL, created_at TEXT);
    CREATE TABLE IF NOT EXISTS deliveries (
        delivery_id TEXT PRIMARY KEY, route TEXT, created_at TEXT);
    """

    def preferences(self):
        with self.connect() as db:
            row = db.execute("SELECT settings FROM preferences WHERE id=1").fetchone()
            return {**DEFAULTS, **(json.loads(row[0]) if row else {})}

    def configure(self, **updates):
        if updates.keys() - DEFAULTS.keys():
            raise ValueError("Unknown preference")
        with self.connect(write=True) as db:
            row = db.execute("SELECT settings FROM preferences WHERE id=1").fetchone()
            settings: Settings = {**DEFAULTS, **(json.loads(row[0]) if row else {}), **updates}
            try:
                ZoneInfo(settings["timezone"])
            except (ZoneInfoNotFoundError, TypeError) as exc:
                raise ValueError("Invalid timezone") from exc
            for key in ("start_hour", "end_hour"):
                hour = settings[key]
                if not isinstance(hour, int) or not 0 <= hour < 24:
                    raise ValueError("Hours must be between 0 and 23")
            for key in ("muted_bots", "muted_topics"):
                settings[key] = safe_labels(labels(settings[key]))
            if settings["snooze_until"] is not None:
                settings["snooze_until"] = stamp(settings["snooze_until"])
            db.execute("INSERT OR REPLACE INTO preferences VALUES (1,?)", (encode(settings),))
            return settings

    def items(self, include_dismissed=False):
        with self.connect() as db:
            return [
                record(r, "tags")
                for r in db.execute(
                    """SELECT * FROM inbox WHERE ? OR dismissed_at IS NULL
                ORDER BY id DESC LIMIT 200""",
                    (include_dismissed,),
                )
            ]

    def mark(self, key, field):
        choice(field, ("read_at", "dismissed_at"))
        with self.connect(write=True) as db:
            return record(
                db.execute(
                    f"UPDATE inbox SET {field}=COALESCE({field},?) WHERE id=? RETURNING *", (stamp(), key)
                ).fetchone(),
                "tags",
            )

    def register(self, bot, triggers):
        with self.connect(write=True) as db:
            db.executemany(
                "INSERT INTO routines(bot,title,schedule,enabled) VALUES (?,?,?,?)",
                ((bot, clean(t.title), clean(t.schedule), t.enabled) for t in triggers),
            )

    def routines(self):
        with self.connect() as db:
            return [
                {**r, "enabled": bool(r["enabled"])} for r in db.execute("SELECT * FROM routines ORDER BY id")
            ]

    def edit(self, key, enabled=None, schedule=None):
        with self.connect(write=True) as db:
            item = record(
                db.execute(
                    """UPDATE routines SET enabled=COALESCE(?,enabled),
                schedule=COALESCE(?,schedule) WHERE id=? RETURNING *""",
                    (enabled, clean(schedule) if schedule is not None else None, key),
                ).fetchone()
            )
            return {**item, "enabled": bool(item["enabled"])}

    def log(self, signal, route, reason, fp, now, push):
        bot, title = signal["bot"], signal["title"]
        moment = instant(now)
        delivery = signal.get("delivery_id")
        with self.connect(write=True) as db:
            if delivery:
                row = db.execute("SELECT route FROM deliveries WHERE delivery_id=?", (delivery,)).fetchone()
                if row:
                    return row[0], "already_routed", None
            if (
                route == "inbox"
                and db.execute(
                    """SELECT 1 FROM inbox WHERE fingerprint=? AND created_at>?
                AND created_at<=?""",
                    (fp, stamp(moment - timedelta(minutes=30)), stamp(moment)),
                ).fetchone()
            ):
                route, reason = "suppressed", "duplicate"
            if delivery and route != "urgent":
                db.execute("INSERT INTO deliveries VALUES (?,?,?)", (delivery, route, stamp(moment)))
            if signal["source"] == "cron":
                db.execute(
                    "UPDATE routines SET last_run_at=?,last_result=? WHERE bot=? AND title=?",
                    (stamp(moment), reason, bot, title),
                )
            if route == "suppressed":
                db.execute("INSERT INTO audit VALUES (NULL,?,?,?,?)", (bot, fp, reason, stamp(moment)))
                return route, reason, None
            key = db.execute(
                """INSERT INTO inbox VALUES (NULL,?,?,?,?,?,?,?,?,?,NULL,NULL,?,?)""",
                (
                    signal["source"],
                    bot,
                    title,
                    signal["body"],
                    encode(signal["tags"]),
                    route,
                    reason,
                    fp,
                    stamp(moment),
                    "pending" if push else "silent",
                    signal.get("event_id"),
                ),
            ).lastrowid
            return route, reason, key

    def push_result(self, key, status):
        with self.connect(write=True) as db:
            db.execute("UPDATE inbox SET push_status=? WHERE id=?", (status, key))
