#!/usr/bin/env python3
"""Profile-bound JSON CLI. Record contents arrive on stdin, not the command line."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from personal_pack.hub.records import delete_record, list_records, put_record


def _payload() -> dict:
    data = json.load(sys.stdin)
    if not isinstance(data, dict) or not {'kind', 'title'} <= data.keys():
        raise ValueError('Expected JSON with kind and title on stdin')
    if data.keys() - {'kind', 'title', 'body', 'fields'}:
        raise ValueError('Only kind, title, body and fields are accepted')
    return {'body': '', 'fields': {}, **data}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('list', 'put', 'delete'):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.add_argument('--shared', action='store_true', help='Use the collective instead of private records')
        if name != 'list':
            cmd.add_argument('--confirm-shared', action='store_true', help='Owner approved this shared change')
        if name == 'list':
            cmd.add_argument('--query', default='')
        elif name == 'put':
            cmd.add_argument('--id', help='Replace an existing record instead of creating one')
        else:
            cmd.add_argument('id')
    args = parser.parse_args()
    home = Path(os.environ.get('HERMES_HOME', ''))
    if not home.is_absolute() or not home.is_dir():
        parser.error('HERMES_HOME must identify the active local profile directory')
    if args.command != 'list' and args.shared != args.confirm_shared:
        parser.error('Shared changes require both --shared and --confirm-shared')
    try:
        if args.command == 'list':
            result = list_records(home, args.shared, args.query)
        elif args.command == 'put':
            result = put_record(home, args.shared, record_id=args.id, **_payload())
        else:
            result = {'deleted': delete_record(home, args.shared, args.id)}
    except (ValueError, RecursionError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
