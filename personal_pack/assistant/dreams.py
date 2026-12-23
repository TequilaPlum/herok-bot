"""Per-profile P1/P2 layered memory & offline Dreams CLI and authenticated chat hook."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from hermes_constants import named_profile_is_live

from .dream_layers import (
    DreamRunResult,
    forget_dream_items,
    handle_dream_note,
    inspect_dream_status,
    list_dream_versions,
    query_dream_records,
    rollback_dream_version,
    run_profile_dreams,
)

_PROFILE_NAME_RE = re.compile(r'[\w-]+')


def _is_assistant_enabled(root: Path) -> bool:
    if not isinstance(root, Path) or not root.is_absolute() or '..' in root.parts:
        raise ValueError('Expected an absolute local root path')
    if root.is_symlink():
        raise ValueError('Root path cannot be a symlink')
    pdata = root / 'personal-data'
    if pdata.is_symlink():
        raise ValueError('personal-data cannot be a symlink')
    marker = pdata / 'assistant-v1'
    if marker.is_symlink():
        raise ValueError('assistant-v1 marker cannot be a symlink')
    return marker.is_file()


def discover_assistant_profiles(root: Path) -> dict[str, Path]:
    """Return ``{profile_name: home_path}`` for an assistant-enabled root and all live profiles."""
    if not _is_assistant_enabled(root):
        return {}
    found: dict[str, Path] = {'default': root}
    profiles_dir = root / 'profiles'
    if profiles_dir.is_symlink():
        raise ValueError('profiles directory cannot be a symlink')
    if profiles_dir.is_dir():
        for entry in sorted(profiles_dir.iterdir()):
            if (
                entry.name != 'default'
                and _PROFILE_NAME_RE.fullmatch(entry.name)
                and not entry.is_symlink()
                and named_profile_is_live(entry)
            ):
                found[entry.name] = entry
    return found


def dream_note(home: Path, text: str, turn_id: str) -> str:
    """Authenticated human-turn entry point for on-demand P1/P2 recall and explicit commands."""
    if not isinstance(home, Path) or not home.is_absolute() or '..' in home.parts:
        return ''
    if home.is_symlink() or home.parent.is_symlink():
        raise ValueError('Profile links are not supported')
    root = home.parent.parent if home.parent.name == 'profiles' else home
    if not _is_assistant_enabled(root):
        return ''
    if not isinstance(text, str) or not text.strip():
        return ''
    return handle_dream_note(home, text, str(turn_id or ''))


def run_dreams_for_root(
    root: Path,
    *,
    apply: bool = False,
    profile: str | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Traverse an assistant-enabled Hermes root and run incremental offline Dreams per profile."""
    targets = discover_assistant_profiles(root)
    if not targets:
        return {
            'root': str(root),
            'assistant_enabled': False,
            'applied': False,
            'profiles': [],
        }
    if profile:
        if profile not in targets:
            raise ValueError(f'Unknown or non-live profile: {profile}')
        targets = {profile: targets[profile]}

    results: list[dict[str, Any]] = []
    for name, home in targets.items():
        res: DreamRunResult = run_profile_dreams(home, name, apply=apply, now=now)
        results.append(asdict(res))

    return {
        'root': str(root),
        'assistant_enabled': True,
        'applied': apply,
        'profile_count': len(results),
        'profiles': results,
    }


def _parse_now(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return datetime.fromisoformat(raw).timestamp()


def _resolve_target_profile(root: Path, profile: str | None) -> tuple[str, Path]:
    targets = discover_assistant_profiles(root)
    if not targets:
        raise ValueError('Personal assistant is not enabled under this root')
    name = profile or 'default'
    if name not in targets:
        raise ValueError(f'Unknown or non-live profile: {name}')
    return name, targets[name]


def _cli_status(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    del now_ts
    targets = discover_assistant_profiles(args.root)
    if not targets:
        return {'root': str(args.root), 'assistant_enabled': False, 'profiles': []}
    if args.profile:
        name, home = _resolve_target_profile(args.root, args.profile)
        targets = {name: home}
    return {
        'root': str(args.root),
        'assistant_enabled': True,
        'profiles': [inspect_dream_status(home, name) for name, home in targets.items()],
    }


def _cli_query(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    targets = discover_assistant_profiles(args.root)
    if not targets:
        return {'root': str(args.root), 'assistant_enabled': False, 'results': {}}
    if args.profile:
        name, home = _resolve_target_profile(args.root, args.profile)
        targets = {name: home}
    results = {
        name: query_dream_records(home, query=args.query or '', include_history=bool(args.history), now=now_ts)
        for name, home in targets.items()
    }
    return {'root': str(args.root), 'assistant_enabled': True, 'history': bool(args.history), 'results': results}


def _cli_versions(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    del now_ts
    name, home = _resolve_target_profile(args.root, args.profile)
    return {'profile': name, 'versions': list_dream_versions(home)}


def _cli_forget(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    name, home = _resolve_target_profile(args.root, args.profile)
    res = forget_dream_items(home, args.forget, apply=bool(args.apply), now=now_ts)
    return {'profile': name, 'dry_run': not args.apply, **res}


def _cli_rollback(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    name, home = _resolve_target_profile(args.root, args.profile)
    res = rollback_dream_version(home, args.rollback, apply=bool(args.apply), now=now_ts)
    return {'profile': name, 'dry_run': not args.apply, **res}


def _cli_dream(args: argparse.Namespace, now_ts: float | None) -> dict[str, Any]:
    return run_dreams_for_root(args.root, apply=bool(args.apply), profile=args.profile, now=now_ts)


_CLI_HANDLERS = {
    'status': _cli_status,
    'query': _cli_query,
    'versions': _cli_versions,
    'forget': _cli_forget,
    'rollback': _cli_rollback,
    'dream': _cli_dream,
}


def _select_action(args: argparse.Namespace) -> str:
    for key in ('status', 'versions', 'forget', 'rollback'):
        if getattr(args, key):
            return key
    if args.query is not None or args.history:
        return 'query'
    return 'dream'


def _format_human(action: str, payload: dict[str, Any]) -> str:
    if action == 'dream':
        if not payload.get('assistant_enabled'):
            return f"[dreams] skipped: personal-data/assistant-v1 not enabled under {payload.get('root')}"
        mode = 'APPLY' if payload.get('applied') else 'DRY-RUN'
        lines = [f"[dreams:{mode}] root={payload['root']} profiles={payload['profile_count']}"]
        for p in payload['profiles']:
            lines.append(
                f"  - {p['profile']}: scanned={p['scanned_messages']} human={p['human_messages']} "
                f"new={p['new_items']} dedup={p['dedup_skipped']} conflicts={p['conflicts_resolved']} "
                f"archived(exp={p['archived_expired']},done={p['archived_completed']}) "
                f"tombstone_skip={p['tombstone_skipped']} cursor={p['cursor_before']}->{p['cursor_after']}"
                + (f" version={p['version_id']}" if p.get('version_id') else '')
            )
        return '\n'.join(lines)
    return json.dumps(payload, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Per-profile P1/P2 layered memory & offline Dreams.')
    parser.add_argument('--root', type=Path, required=True, help='Absolute Hermes root directory.')
    parser.add_argument('--profile', default=None, help='Target profile name (default: all for dream/status/query, "default" for single-profile ops).')
    parser.add_argument('--apply', action='store_true', help='Persist changes (default is dry-run).')
    parser.add_argument('--status', action='store_true', help='Inspect per-profile dream store status.')
    parser.add_argument('--query', nargs='?', const='', default=None, help='Query stored memories.')
    parser.add_argument('--history', action='store_true', help='Include archived/expired/superseded records in --query.')
    parser.add_argument('--forget', default=None, help='Forget matching memory ID or keyword and prevent regeneration.')
    parser.add_argument('--versions', action='store_true', help='List rollback versions for a profile.')
    parser.add_argument('--rollback', default=None, help='Rollback a profile to a specific version ID.')
    parser.add_argument('--now', default=None, help='Override current timestamp (epoch seconds or ISO datetime).')
    parser.add_argument('--json', action='store_true', help='Print machine-readable JSON.')
    args = parser.parse_args(argv)

    try:
        now_ts = _parse_now(args.now)
        action = _select_action(args)
        payload = _CLI_HANDLERS[action](args, now_ts)
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_format_human(action, payload))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
