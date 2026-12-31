"""Per-profile exclusion, durable receipts and source watermarks."""

import json
import sqlite3
from contextlib import closing, contextmanager

from ..storage import Database, encode, private_root, profile_name, shared_root
from ..studio.forge import list_bots


def counts():
    return dict(shared_facts=0, key_events=0, private_memories=0, team_shares=0, pruned=0)


def receipt(bot, at=None, status=None, summary="", changes=None, error=""):
    return dict(
        bot_slug=bot,
        last_run_at=at,
        last_status=status,
        last_summary=summary,
        last_counts=changes or counts(),
        last_error=error,
    )


class DistillState(Database):
    filename = "distiller.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS distill_runs (
        bot_slug TEXT PRIMARY KEY, last_run_at TEXT, last_status TEXT,
        last_summary TEXT, last_counts TEXT, last_error TEXT);
    CREATE TABLE IF NOT EXISTS distill_cursors (
        bot_slug TEXT, source_kind TEXT, cursor TEXT, PRIMARY KEY(bot_slug, source_kind));
    """

    def cursors(self, bot):
        with self.connect() as db:
            return {
                row[0]: json.loads(row[1])
                for row in db.execute(
                    "SELECT source_kind,cursor FROM distill_cursors WHERE bot_slug=?", (bot,)
                )
            }

    def finish(self, result, cursors):
        with self.connect(write=True) as db:
            db.execute(
                """INSERT OR REPLACE INTO distill_runs VALUES
                   (:bot_slug,:last_run_at,:last_status,:last_summary,:last_counts,:last_error)""",
                {**result, "last_counts": encode(result["last_counts"])},
            )
            db.executemany(
                "INSERT OR REPLACE INTO distill_cursors VALUES (?,?,?)",
                ((result["bot_slug"], k, encode(v)) for k, v in cursors.items()),
            )
        return result

    def statuses(self, bots):
        with self.connect() as db:
            stored = {
                row["bot_slug"]: {**row, "last_counts": json.loads(row["last_counts"])}
                for row in db.execute("SELECT * FROM distill_runs")
            }
        return [stored.get(bot, receipt(bot)) for bot in bots]


def status(home):
    return DistillState(shared_root(home)).statuses([profile_name(home)])[0]


def all_statuses(home):
    return DistillState(shared_root(home)).statuses(b["slug"] for b in list_bots(home))


@contextmanager
def claim(home):
    # A dedicated SQLite file per profile avoids locking any user data or other bots
    # across LLM I/O. SQLite drops this reservation even after a process crash.
    path = private_root(home) / "distill-lock.sqlite3"
    if path.is_symlink():
        raise ValueError("Invalid lock path")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            yield False
        else:
            yield True
