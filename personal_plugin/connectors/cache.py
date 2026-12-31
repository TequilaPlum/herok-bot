"""Shared, expiring media cache. Network I/O never holds a SQLite transaction."""

import json
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import timedelta
from uuid import uuid4

from ..redact import safe_labels
from ..storage import Database, encode, instant, labels, record, stamp
from .models import MediaItem, failure, sanitized
from .registry import CONNECTORS


def subscription(row):
    result = record(row, "tags")
    result["enabled"] = bool(result["enabled"])
    return result


class MediaCache(Database):
    filename = "media_cache.sqlite3"
    schema = """
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS media_items (
        canonical_url TEXT PRIMARY KEY, content_hash TEXT NOT NULL, item_json TEXT NOT NULL,
        fetched_at TEXT NOT NULL, expires_at TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS media_hash ON media_items(content_hash);
    CREATE TABLE IF NOT EXISTS aliases (url TEXT PRIMARY KEY, canonical_url TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS fetching (url TEXT PRIMARY KEY, owner TEXT, until REAL);
    CREATE TABLE IF NOT EXISTS subscriptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, bot_slug TEXT NOT NULL, platform TEXT NOT NULL,
        target TEXT NOT NULL, label TEXT NOT NULL, tags TEXT NOT NULL, enabled INTEGER NOT NULL,
        last_checked_at TEXT, last_error_code TEXT, last_error_action TEXT, created_at TEXT NOT NULL,
        UNIQUE(bot_slug,platform,target));
    CREATE TABLE IF NOT EXISTS seen_items (
        subscription_id INTEGER REFERENCES subscriptions(id) ON DELETE CASCADE,
        content_hash TEXT NOT NULL, PRIMARY KEY(subscription_id,content_hash));
    """

    def get(self, url, now=None):
        with self.connect() as db:
            row = db.execute(
                """SELECT item_json FROM media_items WHERE canonical_url=COALESCE(
                (SELECT canonical_url FROM aliases WHERE url=?),?) AND expires_at>?""",
                (url, url, stamp(now)),
            ).fetchone()
        if row:
            return replace(MediaItem(**json.loads(row[0])), from_cache=True)

    def recent(self, platforms=CONNECTORS):
        with self.connect() as db:
            return [
                replace(MediaItem(**json.loads(row[0])), from_cache=True)
                for row in db.execute(
                    """SELECT item_json FROM media_items WHERE expires_at>?
                    AND json_extract(item_json,'$.platform') IN (SELECT value FROM json_each(?))
                    ORDER BY fetched_at DESC LIMIT 50""",
                    (stamp(), encode(list(platforms))),
                )
            ]

    def save(self, item, *, alias=None, ttl=timedelta(days=1), preserve=False):
        item = sanitized(item)
        with self.connect(write=True) as db:
            if (
                preserve
                and db.execute(
                    "SELECT 1 FROM media_items WHERE canonical_url=? AND expires_at>?",
                    (item.canonical_url, stamp()),
                ).fetchone()
            ):
                return item
            db.execute(
                "INSERT OR REPLACE INTO media_items VALUES(?,?,?,?,?)",
                (
                    item.canonical_url,
                    item.content_hash,
                    encode(asdict(item)),
                    item.fetched_at,
                    stamp(instant(item.fetched_at) + ttl),
                ),
            )
            if alias and alias != item.canonical_url:
                db.execute(
                    "INSERT OR REPLACE INTO aliases VALUES(?,?)",
                    (alias, item.canonical_url),
                )
        return item

    def remember_alias(self, alias, canonical):
        with self.connect(write=True) as db:
            db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)", (alias, canonical))

    @contextmanager
    def fetching(self, platform, url):
        # A lease coordinates separate SDK and dashboard processes after simultaneous misses.
        owner = uuid4().hex
        deadline = time.monotonic() + 45
        while True:
            with self.connect(write=True) as db:
                db.execute("DELETE FROM fetching WHERE until<?", (time.time(),))
                acquired = db.execute(
                    "INSERT OR IGNORE INTO fetching VALUES(?,?,?)",
                    (url, owner, time.time() + 300),
                ).rowcount
            if acquired:
                break
            if time.monotonic() >= deadline:
                raise failure(platform, "network_error")
            time.sleep(0.05)
        try:
            yield
        finally:
            with self.connect(write=True) as db:
                db.execute("DELETE FROM fetching WHERE url=? AND owner=?", (url, owner))

    def subscribe(self, bot_slug, platform, target, label="", tags=(), enabled=True):
        target = target.strip()
        if not target or platform not in CONNECTORS:
            raise failure(platform, "unsupported_url")
        source = CONNECTORS[platform]
        source.canonicalize(source.target_url(target))
        safe_labels([target, label])
        values = (
            bot_slug,
            platform,
            target,
            label.strip() or target,
            encode(safe_labels(labels(tags))),
            enabled,
            stamp(),
        )
        with self.connect(write=True) as db:
            row = db.execute(
                """INSERT INTO subscriptions(bot_slug,platform,target,label,tags,enabled,created_at)
                VALUES(?,?,?,?,?,?,?) ON CONFLICT(bot_slug,platform,target) DO UPDATE SET
                label=excluded.label,tags=excluded.tags,enabled=excluded.enabled RETURNING *""",
                values,
            ).fetchone()
            return subscription(row)

    def subscriptions(self, bot_slug=None):
        with self.connect() as db:
            return [
                subscription(r)
                for r in db.execute(
                    "SELECT * FROM subscriptions WHERE ? IS NULL OR bot_slug=? ORDER BY id",
                    (bot_slug, bot_slug),
                )
            ]

    def delete(self, bot_slug, key):
        with self.connect(write=True) as db:
            return subscription(
                db.execute(
                    "DELETE FROM subscriptions WHERE bot_slug=? AND id=? RETURNING *",
                    (bot_slug, key),
                ).fetchone()
            )

    def checked(self, key, now, error=None):
        with self.connect(write=True) as db:
            db.execute(
                "UPDATE subscriptions SET last_checked_at=?,last_error_code=?,last_error_action=? WHERE id=?",
                (
                    stamp(now),
                    error.code if error else None,
                    error.detail()["user_action"] if error else None,
                    key,
                ),
            )

    def claim(self, key, digest):
        with self.connect(write=True) as db:
            return bool(
                db.execute(
                    """INSERT OR IGNORE INTO seen_items SELECT id,? FROM subscriptions
                WHERE id=? AND enabled=1""",
                    (digest, key),
                ).rowcount
            )

    def release(self, key, digest):
        with self.connect(write=True) as db:
            db.execute(
                "DELETE FROM seen_items WHERE subscription_id=? AND content_hash=?",
                (key, digest),
            )
