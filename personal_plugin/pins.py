"""Per-bot pinned messages persisted in private SQLite (capped per bot)."""

from typing import Literal

from .bot_chat import is_synthetic_trigger
from .redact import contains_hard_secret, redact_text
from .storage import Database, fingerprint, private_root, record, stamp

MAX_PINS = 5


def _excerpt(text: str) -> str:
    compact = " ".join(text.split())
    return compact[:160]


class Pins(Database):
    filename = "pins.sqlite3"
    schema = """
    CREATE TABLE IF NOT EXISTS pins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message_id TEXT NOT NULL UNIQUE,
        author TEXT NOT NULL,
        excerpt TEXT NOT NULL,
        content TEXT NOT NULL,
        pinned_by TEXT NOT NULL,
        pinned_at TEXT NOT NULL
    );
    """

    def __init__(self, home):
        super().__init__(private_root(home))
        self.home = home

    def list(self) -> dict:
        with self.connect() as db:
            rows = [
                record(row)
                for row in db.execute("SELECT * FROM pins ORDER BY id DESC LIMIT ?", (MAX_PINS,)).fetchall()
            ]
        return {"items": rows, "max_pins": MAX_PINS}

    def pin(
        self,
        content: str,
        *,
        message_id: str = "",
        author: Literal["user", "assistant"] = "assistant",
        pinned_by: str = "user",
    ) -> dict:
        if author not in ("user", "assistant"):
            raise ValueError("Invalid author")
        cleaned = redact_text(content).strip()
        if not cleaned or is_synthetic_trigger(author, cleaned):
            raise ValueError("Message content cannot be pinned")
        if contains_hard_secret(cleaned):
            raise ValueError("Refusing to pin secret material")
        cleaned = cleaned[:12000]
        mid = message_id.strip()[:120] or ("pin-" + fingerprint(author, cleaned)[:16])
        excerpt = _excerpt(cleaned)
        now = stamp()
        with self.connect(write=True) as db:
            existing = db.execute("SELECT id FROM pins WHERE message_id = ?", (mid,)).fetchone()
            if existing:
                row = db.execute(
                    "UPDATE pins SET author = ?, excerpt = ?, content = ?, pinned_by = ?, pinned_at = ? "
                    "WHERE id = ? RETURNING *",
                    (author, excerpt, cleaned, pinned_by[:24], now, existing[0]),
                ).fetchone()
                return record(row)
            count = db.execute("SELECT COUNT(*) FROM pins").fetchone()[0]
            if count >= MAX_PINS:
                raise ValueError(f"最多置顶 {MAX_PINS} 条消息，请先取消一条旧置顶")
            row = db.execute(
                "INSERT INTO pins(message_id, author, excerpt, content, pinned_by, pinned_at) "
                "VALUES (?, ?, ?, ?, ?, ?) RETURNING *",
                (mid, author, excerpt, cleaned, pinned_by[:24], now),
            ).fetchone()
            return record(row)

    def unpin(self, key: str) -> dict:
        key = str(key).strip()
        if not key:
            raise ValueError("Missing pin identifier")
        with self.connect(write=True) as db:
            if key.isdigit():
                row = db.execute("DELETE FROM pins WHERE id = ? OR message_id = ? RETURNING *", (int(key), key)).fetchone()
            else:
                row = db.execute("DELETE FROM pins WHERE message_id = ? RETURNING *", (key,)).fetchone()
        if not row:
            raise LookupError("Unknown pin")
        return {"removed": True, "item": record(row)}
