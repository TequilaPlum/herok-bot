#!/usr/bin/env python3
"""Import a Markdown migration export from Grok Bot into a Hermes Bot profile."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HKT = timezone(timedelta(hours=8))


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Grok Bot Markdown export into a Hermes Bot.")
    parser.add_argument("--id", required=True, help="Target Hermes bot profile id (e.g. study-assistant).")
    parser.add_argument("--title", default="", help="Friendly display title.")
    parser.add_argument("--color", default="#3b82f6", help="Avatar hex color if creating new bot.")
    parser.add_argument("--input", required=True, help="Path to pasted Grok Bot Markdown export.")
    parser.add_argument("--replace-soul", action="store_true", help="Also append persona notes to SOUL.md.")
    args = parser.parse_args()

    src = Path(args.input)
    if not src.is_file():
        raise SystemExit(f"Input file not found: {src}")
    content = src.read_text(encoding="utf-8").strip()

    manage_script = Path(__file__).with_name("manage_bot.py")
    cmd = [
        sys.executable,
        str(manage_script),
        "update",
        "--id",
        args.id,
        "--color",
        args.color,
        "--shape",
        "blob",
    ]
    if args.title:
        cmd.extend(["--title", args.title])
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(res.stdout)
    home = Path(info["home"])

    mem_dir = home / "memories"
    mem_dir.mkdir(parents=True, exist_ok=True)
    mem_file = mem_dir / "MEMORY.md"
    stamp = datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT")
    block = f"\n\n## Grok Bot 迁移记忆 ({stamp})\n\n{content}\n"
    existing = mem_file.read_text(encoding="utf-8") if mem_file.is_file() else "# Long-Term Memory\n"
    mem_file.write_text(existing.rstrip() + block, encoding="utf-8")

    if args.replace_soul:
        soul_path = home / "SOUL.md"
        existing_soul = soul_path.read_text(encoding="utf-8") if soul_path.is_file() else f"# {args.title or args.id}\n"
        soul_path.write_text(
            existing_soul.rstrip() + f"\n\n## 从 Grok Bot 继承的补充规则 ({stamp})\n\n{content[:3000]}\n",
            encoding="utf-8",
        )

    print(
        json.dumps(
            {
                "status": "ok",
                "id": args.id,
                "memory_file": str(mem_file),
                "imported_chars": len(content),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
