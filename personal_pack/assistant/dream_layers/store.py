"""Per-profile derived dream store, incremental state.db reader, versioning, and tombstones."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, UTC
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from hermes_cli.sqlite_safe_read import connect_tracked
from personal_pack.assistant.provision import read_config

from .extract import MemoryCandidate, extract_candidates
from .redact import extract_plain_user_text, is_synthetic_message, redact_for_excerpt

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seen_uids (
    uid TEXT PRIMARY KEY,
    message_id INTEGER NOT NULL,
    seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    layer TEXT NOT NULL CHECK (layer IN ('P1', 'P2')),
    kind TEXT NOT NULL,
    topic_key TEXT NOT NULL,
    subject_key TEXT NOT NULL,
    value_norm TEXT NOT NULL,
    canonical_fp TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'archived', 'superseded', 'forgotten')),
    archive_reason TEXT NOT NULL DEFAULT '',
    conflict_flag INTEGER NOT NULL DEFAULT 0,
    superseded_by TEXT NOT NULL DEFAULT '',
    supersedes_id TEXT NOT NULL DEFAULT '',
    conflict_note TEXT NOT NULL DEFAULT '',
    source_session_id TEXT NOT NULL,
    source_message_id INTEGER NOT NULL,
    source_message_uid TEXT NOT NULL,
    source_timestamp REAL NOT NULL,
    source_time_text TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    expires_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    archived_at REAL
);
CREATE INDEX IF NOT EXISTS idx_items_status_layer ON items(status, layer, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_items_fp ON items(canonical_fp);
CREATE INDEX IF NOT EXISTS idx_items_subject ON items(subject_key, status);
CREATE TABLE IF NOT EXISTS tombstones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_fp TEXT NOT NULL,
    topic_key TEXT NOT NULL,
    source_message_uid TEXT NOT NULL,
    item_id TEXT NOT NULL,
    summary_hash TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tomb_fp ON tombstones(canonical_fp);
CREATE INDEX IF NOT EXISTS idx_tomb_uid ON tombstones(source_message_uid, topic_key);
CREATE TABLE IF NOT EXISTS versions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL,
    reason TEXT NOT NULL,
    summary TEXT NOT NULL,
    snapshot_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    digest TEXT PRIMARY KEY,
    created INTEGER NOT NULL
);
"""

_ALLOWED_SOURCES = frozenset({'local', 'desktop', 'gui'})
_EXCLUDED_CREATED_SOURCES = frozenset({
    'cron', 'kanban', 'subagent', 'tool', 'oneshot', 'api_server', 'webhook',
})
_MAX_EVIDENCE = 5
_MAX_VERSIONS = 32
_MAX_SEEN_UIDS = 20000
_MAX_SNAPSHOT_UIDS = 5000
_MAX_MESSAGES_PER_RUN = 2000
_BATCH_SIZE = 500
_FORGET_STOPWORDS = frozenset({'记忆', '全部', '所有', '这个', '那个', '内容', '记录', '*', 'all'})


@dataclass
class DreamRunResult:
    """Summary of one profile's incremental offline Dreams pass (dry-run or applied)."""

    profile: str
    home: str
    applied: bool = False
    skipped_reason: str = ''
    scanned_messages: int = 0
    human_messages: int = 0
    new_items: int = 0
    dedup_skipped: int = 0
    conflicts_resolved: int = 0
    archived_expired: int = 0
    archived_completed: int = 0
    tombstone_skipped: int = 0
    cursor_before: int = 0
    cursor_after: int = 0
    version_id: str = ''
    planned_changes: list[str] = field(default_factory=list)


def validate_profile_home(home: Path) -> Path:
    """Validate that *home* is an absolute, non-symlinked profile directory under an enabled root."""
    if not isinstance(home, Path) or not home.is_absolute() or '..' in home.parts:
        raise ValueError('Expected an absolute profile home')
    if home.is_symlink() or home.parent.is_symlink():
        raise ValueError('Profile links are not supported')
    root = home.parent.parent if home.parent.name == 'profiles' else home
    if root.is_symlink() or (root / 'personal-data').is_symlink():
        raise ValueError('Root personal-data link is not supported')
    marker = root / 'personal-data' / 'assistant-v1'
    if marker.is_symlink() or not marker.is_file():
        raise ValueError('Personal assistant is not enabled for this root')
    return root


def dream_db_path(home: Path) -> Path:
    """Return the per-profile derived dream SQLite path, rejecting any symlink in the chain."""
    pdata = home / 'personal-data'
    folder = pdata / 'dreams'
    db_path = folder / 'dreams.sqlite3'
    if pdata.is_symlink() or folder.is_symlink() or db_path.is_symlink():
        raise ValueError('Unsafe dream store location')
    return db_path


def _zone(tz_name: str) -> timezone | ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone(timedelta(hours=8))


def _profile_timezone(home: Path) -> str:
    try:
        cfg = read_config(home)
    except (OSError, ValueError):
        return 'Asia/Hong_Kong'
    tz = cfg.get('timezone') if isinstance(cfg, dict) else None
    return tz if isinstance(tz, str) and tz else 'Asia/Hong_Kong'


def _format_ts(ts: float, tz_name: str) -> str:
    dt = datetime.fromtimestamp(ts, _zone(tz_name))
    return dt.strftime('%Y-%m-%d %H:%M')


def _canonical_fp(cand: MemoryCandidate) -> str:
    raw = f'{cand.layer}|{cand.topic_key}|{cand.value_norm}'
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]


def _summary_hash(summary: str) -> str:
    return hashlib.sha256(summary.strip().encode('utf-8')).hexdigest()[:24]


def _norm_cmp(text: str) -> str:
    return ''.join(ch for ch in text.casefold() if ch.isalnum() or '\u4e00' <= ch <= '\u9fff')


def _open_rw(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not db_path.exists():
        db_path.touch(mode=0o600, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=1.0)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _open_ro(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.5)
    conn.row_factory = sqlite3.Row
    return conn


def _load_store_state(db_path: Path) -> dict[str, Any]:
    state: dict[str, Any] = {
        'meta': {'last_message_id': '0', 'last_message_ts': '0', 'current_version_id': ''},
        'seen_uids': {},
        'items': [],
        'tombstones': [],
    }
    if not db_path.is_file():
        return state
    with closing(_open_ro(db_path)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='items'").fetchone():
            return state
        conn.execute('BEGIN')
        for row in conn.execute('SELECT key, value FROM meta'):
            state['meta'][row['key']] = row['value']
        for row in conn.execute('SELECT uid, message_id, seen_at FROM seen_uids'):
            state['seen_uids'][row['uid']] = (row['message_id'], row['seen_at'])
        state['items'] = [dict(row) for row in conn.execute('SELECT * FROM items ORDER BY source_timestamp ASC, source_message_id ASC, rowid ASC')]
        state['tombstones'] = [dict(row) for row in conn.execute('SELECT * FROM tombstones ORDER BY id ASC')]
    return state


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f'PRAGMA table_info({table})')}


def _is_human_local_session(row: dict[str, Any]) -> bool:
    if row.get('source') not in _ALLOWED_SOURCES:
        return False
    created = row.get('created_source') or ''
    if created in _EXCLUDED_CREATED_SOURCES:
        return False
    # Desktop intentionally hides the managed Bot Chat from the ordinary chat list.
    if row.get('hidden') and not (
        row.get('source') == 'local' and created == 'desktop' and row.get('title') == 'Bot Chat'
        and not row.get('parent_session_id')
    ):
        return False
    mc = row.get('model_config')
    if isinstance(mc, str) and '_delegate_from' in mc:
        try:
            parsed = json.loads(mc)
            if isinstance(parsed, dict) and parsed.get('_delegate_from'):
                return False
        except ValueError:
            pass
    return True


def _decode_absorbed_uids(raw: str | None) -> list[str]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    return [u for u in parsed if isinstance(u, str) and u]


def _fetch_new_state_messages(
    home: Path,
    after_id: int,
    max_rows: int = _MAX_MESSAGES_PER_RUN,
) -> tuple[list[dict[str, Any]], int]:
    state_db = home / 'state.db'
    if state_db.is_symlink() or not state_db.is_file():
        return [], after_id
    rows_out: list[dict[str, Any]] = []
    highest_id = after_id
    with closing(
        connect_tracked(state_db.as_uri() + '?mode=ro', tracking_path=state_db, uri=True, timeout=0.5)
    ) as conn:
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'sessions' not in tables or 'messages' not in tables:
            return [], after_id
        scols = _table_columns(conn, 'sessions')
        mcols = _table_columns(conn, 'messages')
        s_created = 's.created_source' if 'created_source' in scols else 'NULL AS created_source'
        s_mc = 's.model_config' if 'model_config' in scols else 'NULL AS model_config'
        s_hidden = 'COALESCE(s.hidden, 0) AS hidden' if 'hidden' in scols else '0 AS hidden'
        s_title = 's.title' if 'title' in scols else 'NULL AS title'
        s_parent = 's.parent_session_id' if 'parent_session_id' in scols else 'NULL AS parent_session_id'
        m_uid = 'm.message_uid' if 'message_uid' in mcols else 'NULL AS message_uid'
        m_abs = 'm.absorbed_message_uids' if 'absorbed_message_uids' in mcols else 'NULL AS absorbed_message_uids'
        m_dk = 'm.display_kind' if 'display_kind' in mcols else 'NULL AS display_kind'
        m_cs = 'COALESCE(m._compressed_summary, 0) AS _compressed_summary' if '_compressed_summary' in mcols else '0 AS _compressed_summary'
        m_act = 'COALESCE(m.active, 1) AS active' if 'active' in mcols else '1 AS active'
        m_comp = 'COALESCE(m.compacted, 0) AS compacted' if 'compacted' in mcols else '0 AS compacted'
        m_tcid = 'm.tool_call_id' if 'tool_call_id' in mcols else 'NULL AS tool_call_id'
        m_tcalls = 'm.tool_calls' if 'tool_calls' in mcols else 'NULL AS tool_calls'
        m_tname = 'm.tool_name' if 'tool_name' in mcols else 'NULL AS tool_name'

        sql = f"""
            SELECT m.id, m.session_id, m.role, m.content, m.timestamp,
                   {m_uid}, {m_abs}, {m_dk}, {m_cs}, {m_act}, {m_comp}, {m_tcid}, {m_tcalls}, {m_tname},
                   s.source, {s_created}, {s_mc}, {s_hidden}, {s_title}, {s_parent}
            FROM messages m
            JOIN sessions s ON m.session_id = s.id
            WHERE m.id > ?
            ORDER BY m.id ASC
            LIMIT ?
        """
        cursor = after_id
        while len(rows_out) < max_rows:
            batch_limit = min(_BATCH_SIZE, max_rows - len(rows_out))
            batch = conn.execute(sql, (cursor, batch_limit)).fetchall()
            if not batch:
                break
            for row in batch:
                d = dict(row)
                cursor = int(d['id'])
                highest_id = max(highest_id, cursor)
                rows_out.append(d)
            if len(batch) < batch_limit:
                break
    return rows_out, highest_id


def _task_matches_completion(item: dict[str, Any], cand: MemoryCandidate) -> bool:
    if item['layer'] != 'P2' or item['status'] != 'active':
        return False
    if item['subject_key'] == cand.subject_key:
        if cand.subject_key.startswith('course:'):
            # Finishing one exercise must not archive a whole course or its other deadlines.
            if item.get('expires_at') is not None or any(word in cand.summary for word in ('期中', '小测', '测验', '作业')):
                return False
            return any(word in cand.summary for word in ('考完了', '结课'))
        return True
    if cand.subject_key.startswith('task:'):
        target = _norm_cmp(cand.subject_key.removeprefix('task:'))
        if len(target) >= 3 and (target in _norm_cmp(item['summary']) or target in _norm_cmp(item['subject_key'])):
            return True
    return False


def _item_conflicts(existing: dict[str, Any], cand: MemoryCandidate, msg_ts: float) -> bool:
    if existing['status'] != 'active':
        return False
    if msg_ts < float(existing['source_timestamp']):
        return False
    if existing['topic_key'] == cand.topic_key and existing['value_norm'] != cand.value_norm:
        return True
    if cand.is_correction and cand.negated_hint:
        hint = _norm_cmp(cand.negated_hint)
        if len(hint) >= 2 and (hint in _norm_cmp(existing['summary']) or hint in _norm_cmp(existing['value_norm'])):
            return True
    return False


def _append_evidence(item: dict[str, Any], uid: str, session_id: str, ts: float, excerpt: str, now: float) -> bool:
    ev = json.loads(item['evidence_json'])
    if any(entry.get('uid') == uid for entry in ev):
        return False
    ev.append({'uid': uid, 'session_id': session_id, 'ts': ts, 'excerpt': excerpt})
    if len(ev) > _MAX_EVIDENCE:
        ev = ev[-_MAX_EVIDENCE:]
    item['evidence_json'] = json.dumps(ev, ensure_ascii=False)
    item['updated_at'] = now
    return True


def _next_version_id(conn: sqlite3.Connection, now: float) -> str:
    row = conn.execute('SELECT COALESCE(MAX(seq), 0) FROM versions').fetchone()
    next_seq = int(row[0]) + 1
    stamp = datetime.fromtimestamp(now, UTC).strftime('%Y%m%dT%H%M%SZ')
    return f'v{next_seq:04d}_{stamp}'


def _build_snapshot_payload(
    meta: dict[str, str],
    items: list[dict[str, Any]],
    seen_uids: dict[str, tuple[int, float]],
    tombstones: list[dict[str, Any]],
) -> str:
    sorted_uids = sorted(seen_uids.items(), key=lambda kv: (kv[1][0], kv[1][1]))[-_MAX_SNAPSHOT_UIDS:]
    payload = {
        'meta': meta,
        'items': items,
        'seen_uids': [[uid, mid, ts] for uid, (mid, ts) in sorted_uids],
        'tombstones': tombstones,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def _persist_state(
    db_path: Path,
    *,
    meta: dict[str, str],
    items: list[dict[str, Any]],
    seen_uids: dict[str, tuple[int, float]],
    tombstones: list[dict[str, Any]],
    reason: str,
    summary: str,
    now: float,
) -> str:
    with closing(_open_rw(db_path)) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        # An intervening forget must win over a slow review of the same history.
        current = conn.execute("SELECT value FROM meta WHERE key='current_version_id'").fetchone()
        if (current[0] if current else '') != meta.get('current_version_id', ''):
            raise sqlite3.OperationalError('Review raced another update; retry with fresh state')
        version_id = _next_version_id(conn, now)
        meta_to_save = {**meta, 'current_version_id': version_id, 'last_run_at': str(now)}

        conn.execute('DELETE FROM meta')
        conn.executemany('INSERT INTO meta(key, value) VALUES (?, ?)', list(meta_to_save.items()))

        conn.execute('DELETE FROM items')
        for item in items:
            conn.execute(
                """INSERT INTO items(
                    id, layer, kind, topic_key, subject_key, value_norm, canonical_fp, summary,
                    status, archive_reason, conflict_flag, superseded_by, supersedes_id, conflict_note,
                    source_session_id, source_message_id, source_message_uid, source_timestamp,
                    source_time_text, evidence_json, tags_json, expires_at, created_at, updated_at, archived_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item['id'], item['layer'], item['kind'], item['topic_key'], item['subject_key'],
                    item['value_norm'], item['canonical_fp'], item['summary'], item['status'],
                    item['archive_reason'], int(item['conflict_flag']), item['superseded_by'],
                    item['supersedes_id'], item['conflict_note'], item['source_session_id'],
                    int(item['source_message_id']), item['source_message_uid'], float(item['source_timestamp']),
                    item['source_time_text'], item['evidence_json'], item['tags_json'],
                    item['expires_at'], float(item['created_at']), float(item['updated_at']), item['archived_at'],
                ),
            )

        conn.execute('DELETE FROM seen_uids')
        trimmed_uids = sorted(seen_uids.items(), key=lambda kv: (kv[1][0], kv[1][1]))[-_MAX_SEEN_UIDS:]
        conn.executemany(
            'INSERT INTO seen_uids(uid, message_id, seen_at) VALUES (?, ?, ?)',
            [(uid, int(mid), float(ts)) for uid, (mid, ts) in trimmed_uids],
        )

        conn.execute('DELETE FROM tombstones')
        for tb in tombstones:
            conn.execute(
                """INSERT INTO tombstones(
                    canonical_fp, topic_key, source_message_uid, item_id, summary_hash, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    tb['canonical_fp'], tb['topic_key'], tb['source_message_uid'],
                    tb['item_id'], tb['summary_hash'], tb['reason'], float(tb['created_at']),
                ),
            )

        if reason == 'forget':
            blocked = {tb['canonical_fp'] for tb in tombstones}
            conn.execute("DELETE FROM items WHERE status='forgotten'")
            items = [i for i in items if i['canonical_fp'] not in blocked]
            for row in conn.execute('SELECT seq,snapshot_json FROM versions').fetchall():
                prior = json.loads(row['snapshot_json'])
                prior['items'] = [i for i in prior['items'] if i['canonical_fp'] not in blocked]
                conn.execute('UPDATE versions SET snapshot_json=? WHERE seq=?', (json.dumps(prior), row['seq']))
        snapshot = _build_snapshot_payload(meta_to_save, items, seen_uids, tombstones)
        conn.execute(
            'INSERT INTO versions(version_id, created_at, reason, summary, snapshot_json) VALUES (?, ?, ?, ?, ?)',
            (version_id, now, reason, summary, snapshot),
        )
        conn.execute(
            'DELETE FROM versions WHERE seq NOT IN (SELECT seq FROM versions ORDER BY seq DESC LIMIT ?)',
            (_MAX_VERSIONS,),
        )
    return version_id


def _apply_candidate(
    cand: MemoryCandidate,
    *,
    msg: dict[str, Any],
    msg_uid: str,
    excerpt: str,
    tz_name: str,
    now: float,
    items: list[dict[str, Any]],
    tomb_fps: set[str],
    tomb_uid_topics: set[tuple[str, str]],
    result: DreamRunResult,
) -> bool:
    fp = _canonical_fp(cand)
    if fp in tomb_fps or (msg_uid, cand.topic_key) in tomb_uid_topics:
        result.tombstone_skipped += 1
        return False

    msg_ts = float(msg['timestamp'])
    msg_id = int(msg['id'])
    session_id = str(msg['session_id'])
    time_text = _format_ts(msg_ts, tz_name)
    short_uid = msg_uid[:12]

    for existing in items:
        if existing['canonical_fp'] == fp and existing['status'] in ('active', 'archived'):
            result.dedup_skipped += 1
            return _append_evidence(existing, msg_uid, session_id, msg_ts, excerpt, now)

    new_id = 'd_' + uuid.uuid4().hex[:12]
    supersedes_ids: list[str] = []

    if cand.is_completion:
        for existing in items:
            if _task_matches_completion(existing, cand):
                existing['status'] = 'archived'
                existing['archive_reason'] = 'completed'
                existing['archived_at'] = now
                existing['superseded_by'] = new_id
                existing['conflict_note'] = f'已完成归档 ({time_text} / {short_uid})'
                existing['updated_at'] = now
                result.archived_completed += 1
                result.planned_changes.append(f'archive-completed:{existing["id"]}:{existing["summary"][:40]}')
        status = 'archived'
        archive_reason = 'completed'
        archived_at: float | None = now
        result.archived_completed += 1
    else:
        for existing in items:
            if _item_conflicts(existing, cand, msg_ts):
                existing['status'] = 'superseded'
                existing['conflict_flag'] = 1
                existing['superseded_by'] = new_id
                existing['conflict_note'] = f'已被较新明确记录取代 ({time_text} / {short_uid})'
                existing['updated_at'] = now
                supersedes_ids.append(existing['id'])
                result.conflicts_resolved += 1
                result.planned_changes.append(f'conflict-superseded:{existing["id"]}->{new_id}')
        if cand.expires_at is not None and cand.expires_at < now:
            status = 'archived'
            archive_reason = 'expired'
            archived_at = now
            result.archived_expired += 1
        else:
            status = 'active'
            archive_reason = ''
            archived_at = None

    new_item = {
        'id': new_id,
        'layer': cand.layer,
        'kind': cand.kind,
        'topic_key': cand.topic_key,
        'subject_key': cand.subject_key,
        'value_norm': cand.value_norm,
        'canonical_fp': fp,
        'summary': cand.summary,
        'status': status,
        'archive_reason': archive_reason,
        'conflict_flag': 1 if (cand.is_correction or supersedes_ids) else 0,
        'superseded_by': '',
        'supersedes_id': ','.join(supersedes_ids),
        'conflict_note': '',
        'source_session_id': session_id,
        'source_message_id': msg_id,
        'source_message_uid': msg_uid,
        'source_timestamp': msg_ts,
        'source_time_text': time_text,
        'evidence_json': json.dumps(
            [{'uid': msg_uid, 'session_id': session_id, 'ts': msg_ts, 'excerpt': excerpt}],
            ensure_ascii=False,
        ),
        'tags_json': json.dumps(list(cand.tags), ensure_ascii=False),
        'expires_at': cand.expires_at,
        'created_at': now,
        'updated_at': now,
        'archived_at': archived_at,
    }
    items.append(new_item)
    result.new_items += 1
    result.planned_changes.append(f'add:{cand.layer}:{new_id}:{cand.summary[:40]}')
    return True


def run_profile_dreams(
    home: Path,
    profile_name: str,
    *,
    apply: bool = False,
    now: float | None = None,
) -> DreamRunResult:
    """Incrementally review human local/desktop history in *home*/state.db and update layered memories."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    now_ts = float(time.time() if now is None else now)
    tz_name = _profile_timezone(home)

    result = DreamRunResult(profile=profile_name, home=str(home))
    state = _load_store_state(db_path)
    meta = state['meta']
    items: list[dict[str, Any]] = state['items']
    seen_uids: dict[str, tuple[int, float]] = state['seen_uids']
    tombstones: list[dict[str, Any]] = state['tombstones']

    tomb_fps = {tb['canonical_fp'] for tb in tombstones}
    tomb_uid_topics = {(tb['source_message_uid'], tb['topic_key']) for tb in tombstones}

    after_id = int(meta.get('last_message_id') or 0)
    result.cursor_before = after_id

    raw_rows, highest_id = _fetch_new_state_messages(home, after_id)
    result.cursor_after = highest_id
    changed = highest_id > after_id

    for msg in raw_rows:
        result.scanned_messages += 1
        if not _is_human_local_session(msg):
            continue
        if not msg.get('active') and not msg.get('compacted'):
            continue
        if msg.get('tool_calls'):
            continue

        msg_id = int(msg['id'])
        raw_uid = msg.get('message_uid')
        msg_uid = raw_uid if isinstance(raw_uid, str) and raw_uid else f'rowid:{msg_id}'
        absorbed = _decode_absorbed_uids(msg.get('absorbed_message_uids'))
        all_uids = [msg_uid, *absorbed]
        if any(uid in seen_uids for uid in all_uids):
            result.dedup_skipped += 1
            continue

        plain = extract_plain_user_text(msg.get('content'))
        if plain.lstrip().startswith(('>', '授权总管：', '授权总管:', '交给 ', '撤销总管授权', '忘掉记忆', '/dreams')):
            continue
        if is_synthetic_message(
            str(msg.get('role') or ''),
            plain,
            msg.get('display_kind'),
            msg.get('_compressed_summary') or 0,
            msg.get('tool_call_id'),
            msg.get('tool_name'),
        ):
            continue

        for uid in all_uids:
            seen_uids[uid] = (msg_id, float(msg['timestamp']))

        result.human_messages += 1
        for cand in extract_candidates(plain, float(msg['timestamp']), tz_name):
            excerpt = redact_for_excerpt(cand.summary)
            if _apply_candidate(
                cand,
                msg=msg,
                msg_uid=msg_uid,
                excerpt=excerpt,
                tz_name=tz_name,
                now=now_ts,
                items=items,
                tomb_fps=tomb_fps,
                tomb_uid_topics=tomb_uid_topics,
                result=result,
            ):
                changed = True

    for existing in items:
        if existing['status'] == 'active' and existing['expires_at'] is not None and float(existing['expires_at']) < now_ts:
            existing['status'] = 'archived'
            existing['archive_reason'] = 'expired'
            existing['archived_at'] = now_ts
            existing['updated_at'] = now_ts
            result.archived_expired += 1
            result.planned_changes.append(f'archive-expired:{existing["id"]}:{existing["summary"][:40]}')
            changed = True

    meta['last_message_id'] = str(highest_id)
    if raw_rows:
        meta['last_message_ts'] = str(max(float(r['timestamp']) for r in raw_rows))
    meta['tz_name'] = tz_name

    if apply and changed:
        summary = (
            f'scanned={result.scanned_messages} new={result.new_items} '
            f'conflicts={result.conflicts_resolved} archived={result.archived_expired + result.archived_completed}'
        )
        result.version_id = _persist_state(
            db_path,
            meta=meta,
            items=items,
            seen_uids=seen_uids,
            tombstones=tombstones,
            reason='dream_cycle',
            summary=summary,
            now=now_ts,
        )
        result.applied = True
    return result


def forget_dream_items(
    home: Path,
    target: str,
    *,
    apply: bool = True,
    event_digest: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Mark matching dream records forgotten and write tombstones to prevent regeneration."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    clean_target = ' '.join(target.strip().split())
    if len(clean_target) < 2 or clean_target.casefold() in _FORGET_STOPWORDS:
        return {'matched': 0, 'forgotten': [], 'applied': False, 'error': '请提供具体记忆 ID 或至少 2 个字的关键词。'}
    if not db_path.is_file():
        return {'matched': 0, 'forgotten': [], 'applied': False, 'duplicate_event': False}

    now_ts = float(time.time() if now is None else now)
    if event_digest:
        with closing(_open_ro(db_path)) as conn:
            if conn.execute('SELECT 1 FROM events WHERE digest = ?', (event_digest,)).fetchone():
                return {'matched': 0, 'forgotten': [], 'applied': False, 'duplicate_event': True}

    state = _load_store_state(db_path)
    items: list[dict[str, Any]] = state['items']
    tombstones: list[dict[str, Any]] = state['tombstones']
    needle = clean_target.casefold()

    matched_items: list[dict[str, Any]] = []
    for item in items:
        if item['status'] == 'forgotten':
            continue
        haystack = ' '.join([item['id'], item['topic_key'], item['subject_key'], item['summary']]).casefold()
        if item['id'].casefold() == needle or needle in haystack:
            matched_items.append(item)

    if not matched_items:
        return {'matched': 0, 'forgotten': [], 'applied': False}

    forgotten_summaries: list[dict[str, str]] = []
    for item in matched_items:
        item['status'] = 'forgotten'
        item['updated_at'] = now_ts
        forgotten_summaries.append({'id': item['id'], 'summary': item['summary']})
        uids = {item['source_message_uid']}
        try:
            for ev in json.loads(item['evidence_json']):
                if isinstance(ev, dict) and isinstance(ev.get('uid'), str):
                    uids.add(ev['uid'])
        except ValueError:
            pass
        s_hash = _summary_hash(item['summary'])
        for uid in sorted(uids):
            tombstones.append({
                'canonical_fp': item['canonical_fp'],
                'topic_key': item['topic_key'],
                'source_message_uid': uid,
                'item_id': item['id'],
                'summary_hash': s_hash,
                'reason': 'user-request',
                'created_at': now_ts,
            })

    version_id = ''
    if apply:
        version_id = _persist_state(
            db_path,
            meta=state['meta'],
            items=items,
            seen_uids=state['seen_uids'],
            tombstones=tombstones,
            reason='forget',
            summary=f'forgotten={len(matched_items)}',
            now=now_ts,
        )
        if event_digest:
            with closing(_open_rw(db_path)) as conn, conn:
                conn.execute('INSERT OR IGNORE INTO events(digest, created) VALUES (?, ?)', (event_digest, int(now_ts)))
                conn.execute('DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT 256)')

    return {
        'matched': len(matched_items),
        'forgotten': forgotten_summaries,
        'applied': apply,
        'version_id': version_id,
    }


def list_dream_versions(home: Path) -> list[dict[str, Any]]:
    """List available rollback snapshots for *home* newest-first."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    if not db_path.is_file():
        return []
    with closing(_open_ro(db_path)) as conn:
        rows = conn.execute(
            'SELECT seq, version_id, created_at, reason, summary FROM versions ORDER BY seq DESC',
        ).fetchall()
    return [dict(r) for r in rows]


def rollback_dream_version(
    home: Path,
    version_id: str,
    *,
    apply: bool = False,
    rewind_cursor: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """Restore a previous version snapshot (dry-run by default), recording a pre-rollback backup."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    if not db_path.is_file():
        raise FileNotFoundError('Dream store does not exist for this profile')
    with closing(_open_ro(db_path)) as conn:
        row = conn.execute(
            'SELECT version_id, created_at, reason, summary, snapshot_json FROM versions WHERE version_id = ?',
            (version_id,),
        ).fetchone()
    if not row:
        raise ValueError(f'Unknown dream version: {version_id}')

    snapshot = json.loads(row['snapshot_json'])
    target_items = snapshot.get('items') or []
    target_meta = dict(snapshot.get('meta') or {})
    target_uids = {uid: (int(mid), float(ts)) for uid, mid, ts in snapshot.get('seen_uids') or []}

    current = _load_store_state(db_path)
    # Rollback is a content operation; it never revokes later privacy decisions.
    target_tombstones = current['tombstones']
    blocked = {tb['canonical_fp'] for tb in target_tombstones}
    target_items = [i for i in target_items if i['canonical_fp'] not in blocked]
    target_meta['current_version_id'] = current['meta']['current_version_id']
    current_cursor = int(current['meta'].get('last_message_id') or 0)
    target_cursor = int(target_meta.get('last_message_id') or 0)
    effective_cursor = target_cursor if rewind_cursor else max(current_cursor, target_cursor)
    target_meta['last_message_id'] = str(effective_cursor)
    if not rewind_cursor:
        # Preserve already-scanned UIDs and high-watermark so scheduled Dreams won't re-ingest rolled-back messages.
        target_uids = {**target_uids, **current['seen_uids']}

    out = {
        'target_version': version_id,
        'current_items': len(current['items']),
        'restored_items': len(target_items),
        'restored_cursor': effective_cursor,
        'applied': False,
        'backup_version': '',
    }
    if not apply:
        return out

    now_ts = float(time.time() if now is None else now)
    new_version = _persist_state(
        db_path,
        meta=target_meta,
        items=target_items,
        seen_uids=target_uids,
        tombstones=target_tombstones,
        reason=f'rollback:{version_id}',
        summary=f'rolled back to {version_id} ({len(target_items)} items)',
        now=now_ts,
    )
    out['applied'] = True
    out['backup_version'] = new_version
    return out


def inspect_dream_status(home: Path, profile_name: str) -> dict[str, Any]:
    """Return bounded status counts and cursor info for one profile."""
    validate_profile_home(home)
    db_path = dream_db_path(home)
    if not db_path.is_file():
        return {
            'profile': profile_name,
            'initialized': False,
            'last_message_id': 0,
            'counts': {},
            'versions': 0,
        }
    with closing(_open_ro(db_path)) as conn:
        meta = {r['key']: r['value'] for r in conn.execute('SELECT key, value FROM meta')}
        counts: dict[str, int] = {}
        for row in conn.execute('SELECT layer, status, COUNT(*) AS cnt FROM items GROUP BY layer, status'):
            counts[f"{row['layer']}:{row['status']}"] = int(row['cnt'])
        tomb_cnt = int(conn.execute('SELECT COUNT(*) FROM tombstones').fetchone()[0])
        ver_cnt = int(conn.execute('SELECT COUNT(*) FROM versions').fetchone()[0])
    return {
        'profile': profile_name,
        'initialized': True,
        'last_message_id': int(meta.get('last_message_id') or 0),
        'current_version_id': meta.get('current_version_id', ''),
        'counts': counts,
        'tombstones': tomb_cnt,
        'versions': ver_cnt,
    }
