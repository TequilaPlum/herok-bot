"""Low-cost offline review, deduplication, and expiration for profile-private adaptations.

Never invokes an LLM, schedules tasks, or touches USER.md / MEMORY.md / SOUL.md / cron.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from personal_pack.assistant.adaptation import (
    ADAPTATIONS,
    BASE_ADAPT_TTL_SECONDS,
    EVENT_TTL_SECONDS,
    FADE_WINDOW_SECONDS,
    MAX_ADAPT_TTL_SECONDS,
    MAX_EVENTS,
    MAX_REINFORCE_COUNT,
    SIGNAL_MAX_GAP_TURNS,
    SIGNAL_TTL_SECONDS,
    STORE_NAME,
    active_explicit_preferences,
    is_blocked_by_preferences,
    verify_home_dir,
    verify_store_path,
)
from personal_pack.hub.inbox import profiles


def decay_weight(expires_at: int, now: int) -> float:
    remaining = expires_at - now
    if remaining <= 0:
        return 0.0
    return round(min(1.0, remaining / BASE_ADAPT_TTL_SECONDS), 3)


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    return bool(
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        ).fetchone()
    )


def _inspect_habits(
    db: sqlite3.Connection,
    now: int,
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> tuple[list[dict[str, object]], list[int], dict[str, tuple[str, int, int, int, int]]]:
    if not _has_table(db, 'habits'):
        return [], [], {}
    rows = db.execute(
        'SELECT rowid, slot, code, count, created_at, updated_at, expires_at '
        'FROM habits ORDER BY updated_at DESC, rowid DESC'
    ).fetchall()
    drop_rowids: list[int] = []
    canonical: dict[str, tuple[str, int, int, int, int]] = {}
    for rowid, slot, code, count, created_at, updated_at, expires_at in rows:
        rid = int(rowid)
        c_at, u_at, e_at = int(created_at), int(updated_at), int(expires_at)
        spec = ADAPTATIONS.get(code)
        if (
            spec is None
            or slot != spec.slot
            or e_at <= now
            or is_blocked_by_preferences(code, pref_topics, pref_choices)
        ):
            drop_rowids.append(rid)
            continue
        bounded_exp = min(e_at, max(u_at, now) + MAX_ADAPT_TTL_SECONDS)
        bounded_cnt = max(1, min(int(count), MAX_REINFORCE_COUNT))
        if spec.slot in canonical:
            prev_code, prev_cnt, prev_created, prev_updated, prev_exp = canonical[spec.slot]
            if prev_code == code:
                merged_cnt = min(MAX_REINFORCE_COUNT, prev_cnt + bounded_cnt)
                canonical[spec.slot] = (
                    prev_code,
                    merged_cnt,
                    min(prev_created, c_at),
                    prev_updated,
                    prev_exp,
                )
            drop_rowids.append(rid)
            continue
        canonical[spec.slot] = (code, bounded_cnt, c_at, u_at, bounded_exp)

    active = [
        {
            'code': code,
            'slot': slot,
            'count': cnt,
            'expires_at': exp,
            'fading': (exp - now) <= FADE_WINDOW_SECONDS,
            'weight': decay_weight(exp, now),
        }
        for slot, (code, cnt, _created, _updated, exp) in sorted(canonical.items())
    ]
    return active, drop_rowids, canonical


def _count_habit_issues(
    db: sqlite3.Connection,
    now: int,
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> tuple[int, int, int]:
    if not _has_table(db, 'habits'):
        return 0, 0, 0
    rows = db.execute('SELECT slot, code, expires_at FROM habits ORDER BY updated_at DESC, rowid DESC').fetchall()
    expired = 0
    superseded = 0
    duplicates = 0
    seen_slots: set[str] = set()
    for slot, code, expires_at in rows:
        spec = ADAPTATIONS.get(code)
        if spec is None or slot != spec.slot or int(expires_at) <= now:
            expired += 1
        elif is_blocked_by_preferences(code, pref_topics, pref_choices):
            superseded += 1
        elif spec.slot in seen_slots:
            duplicates += 1
        else:
            seen_slots.add(spec.slot)
    return expired, superseded, duplicates


def _inspect_signals(
    db: sqlite3.Connection,
    now: int,
    turn_seq: int,
    active_codes: set[str],
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> tuple[int, int]:
    if not _has_table(db, 'signals'):
        return 0, 0
    rows = db.execute(
        'SELECT code, slot, updated_at, last_turn_seq FROM signals ORDER BY updated_at DESC, rowid DESC'
    ).fetchall()
    kept = 0
    stale_or_dup = 0
    seen_codes: set[str] = set()
    for code, slot, updated_at, last_turn_seq in rows:
        spec = ADAPTATIONS.get(code)
        stale = (
            spec is None
            or slot != spec.slot
            or int(updated_at) <= now - SIGNAL_TTL_SECONDS
            or (turn_seq - int(last_turn_seq)) > SIGNAL_MAX_GAP_TURNS
            or code in active_codes
            or code in seen_codes
            or is_blocked_by_preferences(code, pref_topics, pref_choices)
        )
        if stale:
            stale_or_dup += 1
        else:
            seen_codes.add(code)
            kept += 1
    return kept, stale_or_dup


def _inspect_events(db: sqlite3.Connection, now: int) -> int:
    if not _has_table(db, 'events'):
        return 0
    total = int(db.execute('SELECT COUNT(*) FROM events').fetchone()[0])
    old = int(
        db.execute('SELECT COUNT(*) FROM events WHERE created_at <= ?', (now - EVENT_TTL_SECONDS,)).fetchone()[0]
    )
    overflow = max(0, (total - old) - MAX_EVENTS)
    return old + overflow


def _compact_store(
    db: sqlite3.Connection,
    now: int,
    turn_seq: int,
    canonical: dict[str, tuple[str, int, int, int, int]],
    pref_topics: frozenset[str],
    pref_choices: frozenset[str],
) -> int:
    removed = 0
    if _has_table(db, 'habits'):
        before = int(db.execute('SELECT COUNT(*) FROM habits').fetchone()[0])
        db.execute('DELETE FROM habits')
        for slot, (code, cnt, created_at, updated_at, expires_at) in canonical.items():
            db.execute(
                'INSERT INTO habits(slot, code, count, created_at, updated_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)',
                (slot, code, cnt, created_at, updated_at, expires_at),
            )
        removed += max(0, before - len(canonical))

    active_codes = {code for code, *_ in canonical.values()}
    if _has_table(db, 'signals'):
        rows = db.execute(
            'SELECT rowid, code, slot, count, updated_at, last_turn_seq '
            'FROM signals ORDER BY updated_at DESC, rowid DESC'
        ).fetchall()
        seen_codes: set[str] = set()
        for rowid, code, slot, _cnt, updated_at, last_turn_seq in rows:
            spec = ADAPTATIONS.get(code)
            drop = (
                spec is None
                or slot != spec.slot
                or int(updated_at) <= now - SIGNAL_TTL_SECONDS
                or (turn_seq - int(last_turn_seq)) > SIGNAL_MAX_GAP_TURNS
                or code in active_codes
                or code in seen_codes
                or is_blocked_by_preferences(code, pref_topics, pref_choices)
            )
            if drop:
                removed += db.execute('DELETE FROM signals WHERE rowid = ?', (int(rowid),)).rowcount
            else:
                seen_codes.add(code)

    if _has_table(db, 'events'):
        removed += db.execute('DELETE FROM events WHERE created_at <= ?', (now - EVENT_TTL_SECONDS,)).rowcount
        removed += db.execute(
            f'DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT {MAX_EVENTS})'
        ).rowcount
    return removed


def review_profile(home: Path, *, now: int | None = None, apply: bool = False) -> dict[str, object]:
    """Audit or compact a single profile's adaptation store without touching memory or cron."""
    verify_home_dir(home)
    ts = int(time.time()) if now is None else int(now)
    pref_topics, pref_choices = active_explicit_preferences(home)
    db_path = verify_store_path(home / 'personal-data', STORE_NAME)
    if not db_path.exists():
        return {
            'store_present': False,
            'active': [],
            'pending_signals': 0,
            'expired_habits': 0,
            'superseded_habits': 0,
            'duplicate_habits': 0,
            'stale_signals': 0,
            'expired_events': 0,
            'removed': 0,
        }

    if not apply:
        with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
            seq_row = db.execute("SELECT value FROM meta WHERE key='turn_seq'").fetchone() if _has_table(db, 'meta') else None
            turn_seq = int(seq_row[0]) if seq_row else 0
            active, _drops, canonical = _inspect_habits(db, ts, pref_topics, pref_choices)
            expired, superseded, duplicates = _count_habit_issues(db, ts, pref_topics, pref_choices)
            active_codes = {code for code, *_ in canonical.values()}
            pending_signals, stale_signals = _inspect_signals(
                db, ts, turn_seq, active_codes, pref_topics, pref_choices
            )
            expired_events = _inspect_events(db, ts)
        return {
            'store_present': True,
            'active': active,
            'pending_signals': pending_signals,
            'expired_habits': expired,
            'superseded_habits': superseded,
            'duplicate_habits': duplicates,
            'stale_signals': stale_signals,
            'expired_events': expired_events,
            'removed': 0,
        }

    with closing(sqlite3.connect(db_path, timeout=0.25)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        seq_row = db.execute("SELECT value FROM meta WHERE key='turn_seq'").fetchone() if _has_table(db, 'meta') else None
        turn_seq = int(seq_row[0]) if seq_row else 0
        active, _drops, canonical = _inspect_habits(db, ts, pref_topics, pref_choices)
        expired, superseded, duplicates = _count_habit_issues(db, ts, pref_topics, pref_choices)
        active_codes = {code for code, *_ in canonical.values()}
        _pending_before, stale_signals = _inspect_signals(
            db, ts, turn_seq, active_codes, pref_topics, pref_choices
        )
        expired_events = _inspect_events(db, ts)
        removed = _compact_store(db, ts, turn_seq, canonical, pref_topics, pref_choices)
        pending_after, _ = _inspect_signals(db, ts, turn_seq, active_codes, pref_topics, pref_choices)
    return {
        'store_present': True,
        'active': active,
        'pending_signals': pending_after,
        'expired_habits': expired,
        'superseded_habits': superseded,
        'duplicate_habits': duplicates,
        'stale_signals': stale_signals,
        'expired_events': expired_events,
        'removed': removed,
    }


def review_all(root: Path, *, now: int | None = None, apply: bool = False) -> dict[str, dict[str, object]]:
    """Review all roles under an installation root safely without following unsafe links."""
    verify_home_dir(root)
    ts = int(time.time()) if now is None else int(now)
    results: dict[str, dict[str, object]] = {}
    for name, home in profiles(root).items():
        try:
            results[name] = review_profile(home, now=ts, apply=apply)
        except (ValueError, OSError, sqlite3.Error):
            results[name] = {'store_present': False, 'status': 'unsafe_or_unavailable', 'removed': 0}
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path, help='Absolute profile home or root home')
    parser.add_argument('--apply', action='store_true', help='Prune expired/duplicate/superseded rows in place')
    parser.add_argument('--single', action='store_true', help='Review target as a single profile instead of a root')
    parser.add_argument('--now', type=int, default=None, help='Override epoch timestamp for deterministic audits')
    args = parser.parse_args(argv)
    target = args.target
    report = (
        review_profile(target, now=args.now, apply=args.apply)
        if args.single or target.parent.name == 'profiles'
        else review_all(target, now=args.now, apply=args.apply)
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
