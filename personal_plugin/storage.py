"""Profile paths and short, transactional SQLite operations."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

IMPORTANCE = ("low", "normal", "high", "urgent")


def profiles_root(home: Path) -> Path:
    home = Path(home).resolve()
    return home.parent.parent if home.parent.name == "profiles" else home


def profile_name(home: Path) -> str:
    home = Path(home).resolve()
    return home.name if home.parent.name == "profiles" else "default"


def private_root(home: Path) -> Path:
    path = Path(home).resolve() / "personal-data"
    if path.is_symlink():
        raise ValueError("Invalid storage directory")
    return path


def shared_root(home: Path) -> Path:
    return private_root(profiles_root(home))


def instant(value: datetime | str | None = None) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    stamp = value or datetime.now(UTC)
    if stamp.tzinfo is None:
        raise ValueError("Include a timezone in the timestamp")
    return stamp.astimezone(UTC)


def stamp(value=None) -> str:
    return instant(value).isoformat(timespec="microseconds")


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(*values) -> str:
    return hashlib.sha256(encode(values).encode()).hexdigest()


def choice(value, choices):
    if value not in choices:
        raise ValueError(f"Expected one of {', '.join(choices)}")
    return value


def labels(values) -> list[str]:
    if isinstance(values, str):
        values = values.split(",")
    return sorted({s.strip() for s in values if s.strip()})


def record(row, *fields) -> dict:
    if row is None:
        raise LookupError("Record not found")
    result = dict(row)
    for field in fields:
        result[field] = json.loads(result[field])
    return result


class Database:
    filename: str
    schema: str

    def __init__(self, root: Path):
        self.path = Path(root) / self.filename

    @contextmanager
    def connect(self, *, write=False):
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ValueError("Invalid storage path")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.executescript(self.schema)
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()
