#!/usr/bin/env python3
"""Personal Bot Architect CLI: create, list, audit, update, and archive Hermes Bot profiles.

Used by the Chief/Main Bot (bot-architect skill) to spawn and organize specialist
bots with Grok-Bot style metadata (Chinese display title, blob avatar color/shape,
section grouping, SOUL.md persona + approval boundaries, and model inheritance).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import sqlite3
import time
from pathlib import Path
from typing import Any

# Development checkout or installed pack run by the service interpreter.
_checkout = Path(__file__).resolve().parents[2]
if (_checkout / "hermes_cli" / "profiles.py").is_file():
    sys.path.insert(0, str(_checkout))
import hermes_yaml as yaml

VALID_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")


def _root_home() -> Path:
    raw = os.environ.get("HERMES_ROOT_HOME") or os.environ.get("HERMES_HOME")
    if raw:
        p = Path(raw).expanduser().resolve()
        if p.parent.name == "profiles":
            return p.parent.parent
        return p
    return (Path.home() / ".hermes").resolve()


def _profile_dir(root: Path, bot_id: str) -> Path:
    if bot_id == "default":
        return root
    return root / "profiles" / bot_id


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _save_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    tmp.replace(path)


def _routine_health(home: Path) -> dict:
    """Aggregate friction without handing the chief private prompts or delivery bodies."""
    jobs_file = home / "cron" / "jobs.json"
    if not jobs_file.is_file():
        return {"cron_jobs": 0}
    try:
        raw = json.loads(jobs_file.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {"cron_jobs": None, "review": "unavailable"}
    rows = raw.get("jobs") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        return {"cron_jobs": None, "review": "unavailable"}
    enabled = [job for job in rows if isinstance(job, dict) and job.get("enabled", True)]
    signatures = {json.dumps([j.get(k) for k in ("schedule", "prompt", "script", "skills", "deliver")],
                            sort_keys=True) for j in enabled}
    return {"cron_jobs": len(rows), "enabled_jobs": len(enabled),
            "possible_duplicates": len(enabled) - len(signatures),
            "needs_review": sum(bool(j.get("last_delivery_error") or j.get("failure_streak")) for j in enabled)}


def _last_activity(home: Path) -> str:
    db = home / "state.db"
    if not db.is_file():
        return "never"
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        row = conn.execute("SELECT MAX(coalesce(last_activity_at,started_at)) FROM sessions").fetchone()
        conn.close()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return "unknown"


def cmd_list(args: argparse.Namespace) -> int:
    root = _root_home()
    rows = []
    candidates = [("default", root)]
    profiles_root = root / "profiles"
    if profiles_root.is_dir():
        for entry in sorted(profiles_root.iterdir()):
            if entry.is_dir() and not entry.name.startswith("."):
                candidates.append((entry.name, entry))

    for bot_id, home in candidates:
        meta = _load_yaml(home / "profile.yaml")
        bots_ui = (meta.get("ui_meta") or {}).get("hermes-bots") or {}
        mem_file = home / "memories" / "MEMORY.md"
        mem_lines = len(mem_file.read_text(encoding="utf-8").splitlines()) if mem_file.is_file() else 0
        rows.append(
            {
                "id": bot_id,
                "title": bots_ui.get("title") or meta.get("display_name") or bot_id,
                "description": bots_ui.get("description") or meta.get("description") or "",
                "color": bots_ui.get("color", ""),
                "shape": bots_ui.get("shape", "blob"),
                "section": bots_ui.get("sectionName") or "",
                "hidden": bool(bots_ui.get("hidden", False)),
                "pinned": bool(bots_ui.get("pinned", False)),
                **_routine_health(home),
                "memory_lines": mem_lines,
                "has_soul": (home / "SOUL.md").is_file(),
                "has_telegram_token": (home / ".env").is_file()
                and "TELEGRAM_BOT_TOKEN=" in (home / ".env").read_text(encoding="utf-8", errors="ignore"),
                "last_activity": _last_activity(home),
            }
        )
    print(json.dumps({"root": str(root), "count": len(rows), "bots": rows}, ensure_ascii=False, indent=2))
    return 0


def cmd_upsert(args: argparse.Namespace, *, create_only: bool) -> int:
    root = _root_home()
    bot_id = args.id.strip().lower()
    if bot_id != "default" and not VALID_ID_RE.match(bot_id):
        raise SystemExit(f"Invalid bot id '{bot_id}': use lowercase letters, digits, hyphens (max 48 chars).")

    home = _profile_dir(root, bot_id)
    # The installed pack lives next to this script; the Hermes interpreter supplies the profile service.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from assistant.provision import ProfileCreateRequest, atomic_text, create_role, managed_soul

    if home.is_symlink() or (root / "profiles").is_symlink():
        raise SystemExit("Refusing linked profile")
    if create_only and (home.exists() or bot_id == "default"):
        raise SystemExit(f"Bot '{bot_id}' already exists. Use 'update' instead.")
    requested = Path(args.soul_file).read_text(encoding="utf-8") if args.soul_file else args.soul
    if not home.exists() and bot_id != "default":
        result = create_role(root, ProfileCreateRequest(
            name=bot_id, description=args.description, soul=requested or None))
        if result.warnings:
            raise SystemExit("; ".join(result.warnings))
    elif requested:
        atomic_text(home / "SOUL.md", managed_soul(requested))
    (home / "memories").mkdir(parents=True, exist_ok=True)

    meta_path = home / "profile.yaml"
    meta = _load_yaml(meta_path)
    ui_meta = meta.get("ui_meta") if isinstance(meta.get("ui_meta"), dict) else {}
    bots_ui = ui_meta.get("hermes-bots") if isinstance(ui_meta.get("hermes-bots"), dict) else {}
    revs = meta.get("_ui_meta_revisions") if isinstance(meta.get("_ui_meta_revisions"), dict) else {}

    now_ms = int(time.time() * 1000)
    if args.title:
        meta["display_name"] = args.title
        bots_ui["title"] = args.title
    if args.description is not None:
        meta["description"] = args.description
        bots_ui["description"] = args.description
    if args.color:
        bots_ui["color"] = args.color
    if args.shape:
        bots_ui["shape"] = args.shape
    if args.section is not None:
        sec_name = args.section.strip()
        if sec_name:
            import hashlib
            sec_id = "sec-" + hashlib.sha1(sec_name.encode("utf-8")).hexdigest()[:10]
            bots_ui["sectionId"] = sec_id
            bots_ui["sectionName"] = sec_name
        else:
            bots_ui.pop("sectionId", None)
            bots_ui.pop("sectionName", None)
    if args.pinned is not None:
        bots_ui["pinned"] = args.pinned
    if args.hidden is not None:
        bots_ui["hidden"] = args.hidden
    if not bots_ui.get("created"):
        bots_ui["created"] = now_ms

    ui_meta["hermes-bots"] = bots_ui
    meta["name"] = bot_id
    meta["ui_meta"] = ui_meta
    revs["hermes-bots"] = int(revs.get("hermes-bots") or 0) + 1
    meta["_ui_meta_revisions"] = revs
    _save_yaml(meta_path, meta)

    if _load_yaml(meta_path).get("name") != bot_id:
        raise SystemExit("Role metadata verification failed")

    print(
        json.dumps(
            {
                "status": "ok",
                "action": "created" if create_only else "updated",
                "id": bot_id,
                "title": bots_ui.get("title", bot_id),
                "home": str(home),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage personal Hermes Bots.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List and audit all bots.")

    for name in ("create", "update"):
        p = sub.add_parser(name, help=f"{name.capitalize()} a bot profile.")
        p.add_argument("--id", required=True, help="Bot profile slug (e.g. study-assistant).")
        p.add_argument("--title", default="", help="Chinese/friendly display title.")
        p.add_argument("--description", default=None, help="Short role description.")
        p.add_argument("--color", default="", help="Hex avatar color (e.g. #2563eb).")
        p.add_argument("--shape", default="blob", help="Avatar shape (default: blob).")
        p.add_argument("--section", default=None, help="Sidebar section display name (e.g. 学习成长).")
        p.add_argument("--soul", default="", help="Inline SOUL.md content.")
        p.add_argument("--soul-file", default="", help="Path to SOUL.md content file.")
        p.add_argument("--pinned", action=argparse.BooleanOptionalAction, default=None)
        p.add_argument("--hidden", action=argparse.BooleanOptionalAction, default=None)

    args = parser.parse_args()
    if args.cmd == "list":
        return cmd_list(args)
    return cmd_upsert(args, create_only=(args.cmd == "create"))


if __name__ == "__main__":
    raise SystemExit(main())
