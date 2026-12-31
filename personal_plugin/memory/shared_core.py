"""User-managed facts and dated events. Revocation preserves a visible audit entry."""

import unicodedata
from datetime import timedelta

from ..redact import clean, redact_text, safe_labels
from ..storage import Database, IMPORTANCE, choice, encode, fingerprint, instant, labels, record, stamp

CATEGORIES = ("identity", "schedule", "health", "goal", "preference", "constraint")


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _identity(table, row):
    if table == "facts":
        return fingerprint(table, normalized(row["content"]))
    return fingerprint(table, normalized(row["title"]), stamp(row["event_time"]))


class SharedCore(Database):
    filename = "shared_core.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS facts (
        id INTEGER PRIMARY KEY, category TEXT, title TEXT, content TEXT, tags TEXT,
        allowed_bots TEXT, created_at TEXT, updated_at TEXT, revoked_at TEXT);
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, title TEXT, summary TEXT, event_time TEXT, importance TEXT,
        tags TEXT, source_bot TEXT, created_at TEXT, revoked_at TEXT);
    CREATE TABLE IF NOT EXISTS shared_tombstones (
        canonical_fp TEXT PRIMARY KEY, revoked_at TEXT);
    CREATE INDEX IF NOT EXISTS upcoming ON events(event_time);
    """

    def save_fact(self, category, title, content, tags=(), allowed_bots=(), id=None):
        fields = dict(
            category=choice(category, CATEGORIES),
            title=clean(title),
            content=clean(content),
            tags=encode(safe_labels(labels(tags))),
            allowed_bots=encode(safe_labels(labels(allowed_bots))),
            updated_at=stamp(),
        )
        return self._save("facts", fields, id)

    def save_event(
        self, title, summary, event_time, importance="normal", tags=(), source_bot="default", id=None
    ):
        fields = dict(
            title=clean(title),
            summary=redact_text(summary),
            event_time=stamp(event_time),
            importance=choice(importance, IMPORTANCE),
            tags=encode(safe_labels(labels(tags))),
            source_bot=source_bot,
        )
        return self._save("events", fields, id)

    def _save(self, table, fields, key):
        with self.connect(write=True) as db:
            return self._write(db, table, fields, key)

    @staticmethod
    def _write(db, table, fields, key):
        if key is None:
            fields["created_at"] = stamp()
            key = db.execute(
                f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
                tuple(fields.values()),
            ).lastrowid
        else:
            columns = ",".join(f"{name}=?" for name in fields)
            if not db.execute(
                f"UPDATE {table} SET {columns} WHERE id=? AND revoked_at IS NULL", (*fields.values(), key)
            ).rowcount:
                raise LookupError("No active record")
        row = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
        return record(row, "tags", "allowed_bots") if table == "facts" else record(row, "tags")

    @staticmethod
    def _bury(db, table, row, at):
        db.execute("INSERT OR IGNORE INTO shared_tombstones VALUES (?,?)", (_identity(table, row), at))

    def revoke(self, table, key):
        choice(table, ("facts", "events"))
        with self.connect(write=True) as db:
            row = db.execute(
                f"UPDATE {table} SET revoked_at=COALESCE(revoked_at,?) WHERE id=? RETURNING *", (stamp(), key)
            ).fetchone()
            if row is None:
                raise LookupError("Record not found")
            self._bury(db, table, row, row["revoked_at"])
        return {"id": key, "revoked": True}

    def prune(self, now):
        with self.connect(write=True) as db:
            rows = db.execute(
                "UPDATE events SET revoked_at=? WHERE revoked_at IS NULL AND event_time<? RETURNING *",
                (stamp(now), stamp(instant(now) - timedelta(hours=24))),
            ).fetchall()
            for row in rows:
                self._bury(db, "events", row, row["revoked_at"])
            return len(rows)

    def merge_extracted(self, table, item, bot, snapshot):
        """Check tombstones and resolve duplicates inside the same transaction as the write."""
        choice(table, ("facts", "events"))
        fields = dict(item)
        key = fields.pop("id")
        fields["title"] = clean(fields["title"])
        if table == "facts":
            fields["content"] = clean(fields["content"])
        else:
            fields["event_time"] = stamp(fields["event_time"])
        with self.connect(write=True) as db:
            # Upgrade pre-distiller revocations on first use, including user-deleted events.
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                for kind in ("facts", "events"):
                    for row in db.execute(f"SELECT * FROM {kind} WHERE revoked_at IS NOT NULL"):
                        self._bury(db, kind, row, row["revoked_at"])
                db.execute("PRAGMA user_version=1")
            if db.execute(
                "SELECT 1 FROM shared_tombstones WHERE canonical_fp=?", (_identity(table, fields),)
            ).fetchone():
                return False
            rows = db.execute(f"SELECT * FROM {table} WHERE revoked_at IS NULL")
            match = None
            for row in rows:
                same = normalized(row["title"]) == normalized(fields["title"])
                if table == "events":
                    same = same and row["event_time"] == fields["event_time"]
                if key == row["id"] or (key is None and same):
                    match = row
                    break
            if key is not None and (match is None or key not in snapshot):
                return False
            if match:
                key = match["id"]
                # Do not overwrite a concurrent user edit, another profile's scoped fact,
                # or an exact replay after a partial run.
                previous = snapshot.get(key)
                if table == "facts" and match["allowed_bots"] != "[]":
                    return False
                if not previous or any(match[k] != previous[k] for k in fields):
                    return False
                if all(match[k] == v for k, v in fields.items()):
                    return False
            else:
                fields["tags"] = "[]"
                if table == "facts":
                    fields["allowed_bots"] = "[]"
                else:
                    fields["source_bot"] = bot
            if table == "facts":
                fields["updated_at"] = stamp()
            self._write(db, table, fields, key)
            return True

    def facts(self, profile_name=None, include_revoked=False):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM facts WHERE ? OR revoked_at IS NULL ORDER BY updated_at DESC",
                (include_revoked,),
            )
            return [
                item
                for row in rows
                if (item := record(row, "tags", "allowed_bots"))
                and (profile_name is None or not item["allowed_bots"] or profile_name in item["allowed_bots"])
            ]

    def events(self, include_revoked=False):
        with self.connect() as db:
            return [
                record(row, "tags")
                for row in db.execute(
                    "SELECT * FROM events WHERE ? OR revoked_at IS NULL ORDER BY event_time",
                    (include_revoked,),
                )
            ]

    def upcoming(self, now=None, hours=168):
        start = instant(now)
        with self.connect() as db:
            return [
                record(row, "tags")
                for row in db.execute(
                    "SELECT * FROM events WHERE revoked_at IS NULL AND event_time BETWEEN ? AND ? ORDER BY event_time",
                    (stamp(start), stamp(start + timedelta(hours=hours))),
                )
            ]
