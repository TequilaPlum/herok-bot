"""Local records for one trusted profile home; sharing uses a separate database."""

import json
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path


_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    fields TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    author TEXT NOT NULL
)
"""


def _location(home: Path, shared: bool) -> tuple[Path, str]:
    if not isinstance(home, Path) or not home.is_absolute() or '..' in home.parts:
        raise ValueError('Expected an absolute profile home')
    if not isinstance(shared, bool):
        raise ValueError('shared must be a boolean')
    named = home.parent.name == 'profiles'
    if home.is_symlink() or (named and home.parent.is_symlink()):
        raise ValueError('Profile links are not supported')
    root = home.parent.parent if named else home
    directory = (root if shared else home) / 'personal-data'
    path = directory / ('shared.sqlite3' if shared else 'records.sqlite3')
    if directory.is_symlink() or path.is_symlink():
        raise ValueError('Record storage cannot be a link')
    return path, home.name if named else 'default'


@contextmanager
def _connect(path: Path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute(_SCHEMA)
        yield db


def _text(value: str, name: str, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum or '\x00' in value:
        raise ValueError(f'{name} must be a string of at most {maximum} characters without NUL')
    value.encode('utf-8')
    return value


def _id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{32}', value):
        raise ValueError('Invalid record ID')
    return value


def _encode_fields(fields: dict) -> str:
    if not isinstance(fields, dict):
        raise ValueError('fields must be a JSON object')
    try:
        encoded = json.dumps(fields, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        if len(encoded.encode('utf-8')) > 65536 or json.loads(encoded) != fields:
            raise ValueError('Invalid JSON fields')
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError('fields must be JSON-compatible and at most 64 KiB') from exc
    return encoded


def _record(row: sqlite3.Row) -> dict:
    return {**row, 'fields': json.loads(row['fields'])}


def list_records(home: Path, shared: bool, query: str = '') -> list[dict]:
    path, _ = _location(home, shared)
    term = _text(query, 'query', 512).strip().casefold()
    if not path.exists():
        return []
    with _connect(path) as db:
        return [
            _record(row)
            for row in db.execute('SELECT * FROM records ORDER BY updated_at DESC, rowid DESC')
            if not term or any(term in row[key].casefold() for key in ('kind', 'title', 'body', 'fields'))
        ]


def put_record(
    home: Path, shared: bool, *, kind: str, title: str, body: str, fields: dict,
    record_id: str | None = None,
) -> dict:
    path, author = _location(home, shared)
    kind = _text(kind, 'kind', 64).strip()
    title = _text(title, 'title', 256).strip()
    if not kind or not title:
        raise ValueError('kind and title are required')
    body = _text(body, 'body', 65536)
    encoded = _encode_fields(fields)
    key = uuid.uuid4().hex if record_id is None else _id(record_id)
    with _connect(path) as db:
        values = (kind, title, body, encoded, int(time.time()), author, key)
        if record_id is None:
            db.execute(
                'INSERT INTO records (kind, title, body, fields, updated_at, author, id) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)', values,
            )
        else:
            # Never upsert an ID supplied by another profile or scope.
            changed = db.execute(
                'UPDATE records SET kind=?, title=?, body=?, fields=?, updated_at=?, author=? '
                'WHERE id=?', values,
            )
            if not changed.rowcount:
                raise ValueError('Record not found in this scope')
        return _record(db.execute('SELECT * FROM records WHERE id=?', (key,)).fetchone())


def delete_record(home: Path, shared: bool, record_id: str) -> bool:
    path, _ = _location(home, shared)
    key = _id(record_id)
    if not path.exists():
        return False
    with _connect(path) as db:
        return bool(db.execute('DELETE FROM records WHERE id=?', (key,)).rowcount)
