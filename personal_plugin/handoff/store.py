"""Durable receipts. Only a runner (or the UI) can advance a dispatch."""

from typing import Literal, TypedDict, cast

from ..redact import clean, redact_text
from ..storage import Database, choice, encode, profile_name, record, shared_root, stamp
from ..studio.forge import bot_home
from .brief import build_context_brief, pointers

TRANSITIONS = {
    "queued": ("running",),
    "running": ("completed", "failed", "needs_approval"),
    "needs_approval": ("running", "failed"),
}


class HandoffRecord(TypedDict):
    id: int
    action: Literal["dispatch_task", "queue_todo"]
    source_bot: str
    target_bot: str
    goal: str
    context_brief: str
    artifacts: list[str]
    status: str
    result_summary: str
    error: str
    target_session_id: str
    brought_back_at: str | None
    created_at: str
    updated_at: str


class Handoffs(Database):
    filename = "handoffs.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS handoffs (
        id INTEGER PRIMARY KEY, action TEXT, source_bot TEXT, target_bot TEXT, goal TEXT,
        context_brief TEXT, artifacts TEXT, status TEXT, result_summary TEXT, error TEXT,
        target_session_id TEXT, brought_back_at TEXT, created_at TEXT, updated_at TEXT);
    CREATE INDEX IF NOT EXISTS pending ON handoffs(target_bot,status,action);
    """

    def __init__(self, home):
        self.home = home
        super().__init__(shared_root(home))

    def create(self, action, target_bot, goal, known_facts="", artifacts=(), runner=None) -> HandoffRecord:
        choice(action, ("dispatch_task", "queue_todo"))
        bot_home(self.home, target_bot)
        brief = build_context_brief(goal, known_facts, artifacts)
        now = stamp()
        with self.connect(write=True) as db:
            receipt = record(
                db.execute(
                    """INSERT INTO handoffs VALUES
                (NULL,?,?,?,?,?,?,'queued','','','',NULL,?,?) RETURNING *""",
                    (
                        action,
                        profile_name(self.home),
                        target_bot,
                        clean(goal),
                        brief,
                        encode(pointers(artifacts)),
                        now,
                        now,
                    ),
                ).fetchone(),
                "artifacts",
            )
        if action == "queue_todo" or runner is None:
            return cast(HandoffRecord, receipt)
        running = self.transition(receipt["id"], "running")
        try:
            outcome = runner(running)
            return self.transition(receipt["id"], **outcome)
        except Exception as exc:
            return self.transition(receipt["id"], "failed", error=str(exc))

    def list(self, bot=None):
        with self.connect() as db:
            return [
                record(row, "artifacts")
                for row in db.execute(
                    """SELECT * FROM handoffs
                WHERE ? IS NULL OR source_bot=? OR target_bot=? ORDER BY id DESC""",
                    (bot, bot, bot),
                )
            ]

    def transition(self, key, status, result_summary="", error="", target_session_id=""):
        with self.connect(write=True) as db:
            current = record(db.execute("SELECT * FROM handoffs WHERE id=?", (key,)).fetchone())
            if status not in TRANSITIONS.get(current["status"], ()):
                raise ValueError(f"Invalid transition from {current['status']} to {status}")
            return record(
                db.execute(
                    """UPDATE handoffs SET status=?,result_summary=?,error=?,
                target_session_id=?,updated_at=? WHERE id=? RETURNING *""",
                    (
                        status,
                        redact_text(result_summary),
                        redact_text(error),
                        redact_text(target_session_id) or current["target_session_id"],
                        stamp(),
                        key,
                    ),
                ).fetchone(),
                "artifacts",
            )

    def todos(self, bot, *, consume=False, session_id="", limit=2):
        with self.connect(write=consume) as db:
            items = [
                record(r, "artifacts")
                for r in db.execute(
                    """SELECT * FROM handoffs
                WHERE action='queue_todo' AND status='queued' AND target_bot=? ORDER BY id LIMIT ?""",
                    (bot, limit),
                )
            ]
            if consume:
                db.executemany(
                    "UPDATE handoffs SET status='running',target_session_id=?,updated_at=? WHERE id=?",
                    ((session_id, stamp(), item["id"]) for item in items),
                )
            return items

    def bring_back(self, key):
        with self.connect(write=True) as db:
            row = record(db.execute("SELECT * FROM handoffs WHERE id=?", (key,)).fetchone())
            if row["status"] not in ("completed", "failed"):
                raise ValueError("Task has no final result")
            now = row["brought_back_at"] or stamp()
            db.execute("UPDATE handoffs SET brought_back_at=?,updated_at=? WHERE id=?", (now, now, key))
            result = row["result_summary"] or row["error"]
            return {
                "id": key,
                "brought_back_at": now,
                "source_bot": row["source_bot"],
                "card": redact_text(f"{row['target_bot']} · {row['status']}\n{row['goal'][:120]}\n{result}")[
                    :600
                ],
            }
