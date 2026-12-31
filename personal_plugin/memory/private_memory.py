"""Per-conversation work, versioned profile facts and explicitly scoped style rules."""

import json
import unicodedata

from ..redact import clean, redact_text
from ..storage import Database, choice, encode, fingerprint, private_root, record, shared_root, stamp


class PrivateMemory(Database):
    filename = "private_memory.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS focus (
        conversation_id TEXT PRIMARY KEY, task TEXT, status TEXT, side_topic TEXT,
        evidence TEXT, step_hold INTEGER);
    CREATE TABLE IF NOT EXISTS memories (
        id INTEGER PRIMARY KEY, tier TEXT, topic_key TEXT, content TEXT, status TEXT,
        evidence TEXT, canonical_fp TEXT, version INTEGER, expires_at TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS active_topic ON memories(topic_key) WHERE status='active';
    CREATE TABLE IF NOT EXISTS tombstones (canonical_fp TEXT PRIMARY KEY, forgotten_at TEXT);
    CREATE TABLE IF NOT EXISTS snapshots (version INTEGER PRIMARY KEY, ids TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS styles (
        scope TEXT, rule_key TEXT, instruction TEXT, revoked_at TEXT, PRIMARY KEY(scope,rule_key));
    """

    def __init__(self, home):
        super().__init__(private_root(home))
        self.home = home

    def set_focus(self, conversation_id, task, status="active", side_topic="", evidence="", step_hold=False):
        choice(status, ("active", "interrupted", "completed"))
        choice(evidence, ("", "taught", "attempted", "mastered"))
        with self.connect(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO focus VALUES (?,?,?,?,?,?)",
                (conversation_id, clean(task), status, redact_text(side_topic), evidence, step_hold),
            )
        return self.focus(conversation_id)

    def focus(self, conversation_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM focus WHERE conversation_id=?", (conversation_id,)).fetchone()
            if row:
                return {**row, "step_hold": bool(row["step_hold"])}

    def _switch(self, conversation_id, expected, new, side_topic):
        with self.connect(write=True) as db:
            if not db.execute(
                "UPDATE focus SET status=?,side_topic=? WHERE conversation_id=? AND status=?",
                (new, side_topic, conversation_id, expected),
            ).rowcount:
                raise ValueError(f"Expected {expected} focus")
        return self.focus(conversation_id)

    def interrupt(self, conversation_id, side_topic):
        return self._switch(conversation_id, "active", "interrupted", clean(side_topic))

    def resume(self, conversation_id):
        return self._switch(conversation_id, "interrupted", "active", "")

    @staticmethod
    def _next(db):
        return db.execute("SELECT COALESCE(MAX(version),0)+1 FROM snapshots").fetchone()[0]

    @staticmethod
    def _snapshot(db, version):
        # Snapshots refer to immutable revisions, so a forget can erase even old payloads.
        ids = [r[0] for r in db.execute("SELECT id FROM memories WHERE status='active'")]
        db.execute("INSERT INTO snapshots VALUES (?,?,?)", (version, encode(ids), stamp()))
        db.execute("DELETE FROM snapshots WHERE version<=?", (version - 32,))

    def remember(self, topic_key, content, tier="P1", evidence="", expires_at=None):
        choice(tier, ("P1", "P2"))
        if (tier == "P2") != bool(expires_at):
            raise ValueError("Only P2 requires an expiry")
        expiry = stamp(expires_at) if expires_at else None
        key, value = clean(topic_key), clean(content)
        normalized = unicodedata.normalize("NFKC", value).casefold()
        fp = fingerprint(" ".join(normalized.split()))
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM tombstones WHERE canonical_fp=?", (fp,)).fetchone():
                raise ValueError("A forgotten memory cannot be restored")
            version = self._next(db)
            db.execute(
                "UPDATE memories SET status='superseded' WHERE topic_key=? AND status='active'", (key,)
            )
            item = db.execute(
                "INSERT INTO memories VALUES (NULL,?,?,?,'active',?,?,?,?) RETURNING *",
                (tier, key, value, redact_text(evidence), fp, version, expiry),
            ).fetchone()
            self._snapshot(db, version)
            return dict(item)

    def memories(self, now=None, history=False):
        with self.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    """
                SELECT * FROM memories WHERE ? OR
                 (status='active' AND (expires_at IS NULL OR expires_at>?)) ORDER BY version DESC
                """,
                    (history, stamp(now)),
                )
            ]

    def forget(self, key):
        with self.connect(write=True) as db:
            fp = record(db.execute("SELECT canonical_fp FROM memories WHERE id=?", (key,)).fetchone())[
                "canonical_fp"
            ]
            db.execute("INSERT OR IGNORE INTO tombstones VALUES (?,?)", (fp, stamp()))
            db.execute(
                "UPDATE memories SET status='archived',content='',evidence='' WHERE canonical_fp=?", (fp,)
            )
            version = self._next(db)
            self._snapshot(db, version)
            return {"version": version, "forgotten": True}

    def versions(self):
        with self.connect() as db:
            return [
                dict(r) for r in db.execute("SELECT version,created_at FROM snapshots ORDER BY version DESC")
            ]

    def rollback(self, version):
        with self.connect(write=True) as db:
            snapshot = record(db.execute("SELECT ids FROM snapshots WHERE version=?", (version,)).fetchone())
            db.execute("UPDATE memories SET status='superseded' WHERE status='active'")
            db.executemany(
                """UPDATE memories SET status='active' WHERE id=?
                AND canonical_fp NOT IN (SELECT canonical_fp FROM tombstones)""",
                ((i,) for i in json.loads(snapshot["ids"])),
            )
            current = self._next(db)
            self._snapshot(db, current)
            return {"version": current, "restored_from": version}

    def _styles(self, scope):
        choice(scope, ("profile", "global"))
        return self if scope == "profile" else PrivateMemory(shared_root(self.home).parent)

    def set_style(self, rule_key, instruction, scope="profile"):
        with self._styles(scope).connect(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO styles VALUES (?,?,?,NULL)",
                (scope, clean(rule_key), clean(instruction)),
            )

    def revoke_style(self, rule_key, scope="profile"):
        with self._styles(scope).connect(write=True) as db:
            db.execute(
                "UPDATE styles SET revoked_at=? WHERE scope=? AND rule_key=?", (stamp(), scope, rule_key)
            )

    def styles(self):
        rules = {}
        for scope in ("global", "profile"):
            with self._styles(scope).connect() as db:
                for row in db.execute("SELECT * FROM styles WHERE scope=? AND revoked_at IS NULL", (scope,)):
                    rules[row["rule_key"]] = dict(row)
        return list(rules.values())
