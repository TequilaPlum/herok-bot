"""Shared, expiring team feed with independent per-recipient delivery receipts."""

from datetime import timedelta

from ..redact import clean, safe_labels
from ..storage import Database, IMPORTANCE, choice, encode, fingerprint, instant, labels, record, stamp


def _event(row):
    return record(row, "target_bots", "target_tags")


def addressed(item, bot_name, bot_tags):
    return (
        bot_name in item["target_bots"]
        or "*" in item["target_bots"]
        or bool(set(bot_tags).intersection(item["target_tags"]))
    )


class EventBus(Database):
    filename = "team_events.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS team_events (
        id INTEGER PRIMARY KEY, source_bot TEXT, topic TEXT, summary TEXT, target_bots TEXT,
        target_tags TEXT, event_time TEXT, importance TEXT, ttl_days INTEGER, expires_at TEXT,
        fingerprint TEXT, created_at TEXT, revoked_at TEXT);
    CREATE INDEX IF NOT EXISTS recent ON team_events(fingerprint,expires_at);
    CREATE TABLE IF NOT EXISTS team_event_reads (
        event_id INTEGER, bot_name TEXT, read_at TEXT, PRIMARY KEY(event_id,bot_name));
    """

    def publish_event(
        self,
        source_bot,
        topic,
        summary,
        target_bots=(),
        target_tags=(),
        event_time="",
        importance="normal",
        ttl_days=7,
        now=None,
    ):
        choice(importance, IMPORTANCE)
        if not 1 <= ttl_days <= 365:
            raise ValueError("TTL must be between 1 and 365 days")
        bots, tags = safe_labels(labels(target_bots)), safe_labels(labels(target_tags))
        if not bots and not tags:
            raise ValueError("Specify target bots or tags")
        topic, summary = clean(topic), clean(summary)
        current = instant(now)
        date = stamp(event_time) if event_time else ""
        fp = fingerprint(source_bot, topic, summary, bots, tags, date, importance)
        with self.connect(write=True) as db:
            existing = db.execute(
                """SELECT * FROM team_events WHERE fingerprint=? AND expires_at>?
                                     AND revoked_at IS NULL""",
                (fp, stamp(current)),
            ).fetchone()
            if existing:
                return {**_event(existing), "duplicate": True}
            item = _event(
                db.execute(
                    """INSERT INTO team_events VALUES
                (NULL,?,?,?,?,?,?,?,?,?,?,?,NULL) RETURNING *""",
                    (
                        source_bot,
                        topic,
                        summary,
                        encode(bots),
                        encode(tags),
                        date or stamp(current),
                        importance,
                        ttl_days,
                        stamp(current + timedelta(days=ttl_days)),
                        fp,
                        stamp(current),
                    ),
                ).fetchone()
            )
        if importance in ("high", "urgent"):
            from ..proactive.router import evaluate_signal

            decision = evaluate_signal(
                self.path.parent,
                dict(
                    source="team",
                    bot=source_bot,
                    title=topic,
                    body=summary,
                    tags=tags,
                    severity=importance,
                    event_id=item["id"],
                ),
                now=current,
            )
            item["route"] = decision.route
        return {**item, "duplicate": False}

    def revoke_event(self, event_id):
        with self.connect(write=True) as db:
            return _event(
                db.execute(
                    """UPDATE team_events SET revoked_at=COALESCE(revoked_at,?)
                WHERE id=? RETURNING *""",
                    (stamp(), event_id),
                ).fetchone()
            )

    def feed(self):
        with self.connect() as db:
            return [_event(row) for row in db.execute("SELECT * FROM team_events ORDER BY id DESC")]

    def recent(self, now):
        with self.connect() as db:
            return [
                _event(row)
                for row in db.execute(
                    """SELECT * FROM team_events WHERE revoked_at IS NULL
                AND expires_at>? AND created_at BETWEEN ? AND ? AND importance IN ('high','urgent')""",
                    (stamp(now), stamp(instant(now) - timedelta(hours=48)), stamp(now)),
                )
            ]

    def query_unread_for_bot(self, bot_name, bot_tags=(), now=None, *, consume=False, limit=None):
        current = stamp(now)
        with self.connect(write=consume) as db:
            rows = db.execute(
                """SELECT * FROM team_events e
                WHERE revoked_at IS NULL AND expires_at>? AND created_at<=?
                AND NOT EXISTS (SELECT 1 FROM team_event_reads WHERE event_id=e.id AND bot_name=?)
                ORDER BY CASE importance WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, id""",
                (current, current, bot_name),
            )
            result = []
            for row in rows:
                item = _event(row)
                if addressed(item, bot_name, bot_tags):
                    result.append(item)
                    if limit and len(result) >= limit:
                        break
            if consume:
                db.executemany(
                    "INSERT INTO team_event_reads VALUES (?,?,?)",
                    ((item["id"], bot_name, current) for item in result),
                )
            return result
