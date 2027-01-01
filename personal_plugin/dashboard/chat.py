"""Read Bot Chat history without waking live agents, including single-shot bootstrap."""

import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from hermes_sdk.services import DashboardServices, SessionReader
from pydantic import BaseModel, ConfigDict, Field

from ..bot_chat import clean_display_text, find_chat, messages_for_chat
from ..pins import Pins
from ..storage import private_root, profile_name
from ..studio.forge import bot_home, list_bots, read_blueprint


def plain_preview(text: str) -> str:
    text = re.sub(r'MEDIA:(?:"[^"\n]+"|[^\s`]+)', "", text)
    text = re.sub(r"!?\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:```[^\n]*|---+\s*$|(?:#{1,6}|>+|[-*+]|\d+[.)])\s+)", "", text)
    text = re.sub(r"`+|\*+|__+|~~+", "", text)
    return " ".join(text.split())[:160]


def _welcome_message(home: Path | None) -> list[dict]:
    if home is None:
        return []
    bp = read_blueprint(home)
    greeting = bp.opening_greeting.strip() if bp and bp.opening_greeting else ""
    if not greeting:
        return []
    bp_file = private_root(home) / "blueprint.json"
    ts = bp_file.stat().st_mtime if bp_file.is_file() else time.time()
    welcome_id = f"welcome-{profile_name(home)}"
    return [
        {
            "id": welcome_id,
            "role": "assistant",
            "text": greeting,
            "timestamp": ts,
            "message_id": welcome_id,
        }
    ]


def _extract_content_text(raw) -> str:
    if isinstance(raw, str):
        stripped = raw.lstrip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    parts = [
                        item.get("text", "")
                        for item in parsed
                        if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)
                    ]
                    if parts:
                        return "\n".join(parts)
            except json.JSONDecodeError:
                pass
        return raw
    return ""


def _parse_reply_metadata(raw) -> dict | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("reply_to"), dict):
        return {"reply_to": parsed["reply_to"]}
    return None


def _session_chain(conn: sqlite3.Connection) -> tuple[str, ...]:
    row = conn.execute(
        "SELECT id FROM sessions "
        "WHERE title = 'Bot Chat' AND source NOT IN ('cron', 'webhook', 'heartbeat') "
        "ORDER BY started_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
    if not row:
        return ()
    # Compression children may leave title NULL while linking via parent_session_id; walk forward to the true tip.
    tip = row[0]
    visited: set[str] = {tip}
    while len(visited) < 30:
        child = conn.execute(
            "SELECT id FROM sessions WHERE parent_session_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (tip,),
        ).fetchone()
        if not child or child[0] in visited:
            break
        tip = child[0]
        visited.add(tip)
    chain: list[str] = []
    seen: set[str] = set()
    current: str | None = tip
    while current and current not in seen and len(chain) < 30:
        seen.add(current)
        chain.append(current)
        parent = conn.execute("SELECT parent_session_id FROM sessions WHERE id = ?", (current,)).fetchone()
        current = parent[0] if parent else None
    chain.reverse()
    return tuple(chain)


def read_sqlite_history(home: Path, limit: int) -> dict:
    """Read a profile's recent Bot Chat messages via strict read-only SQLite."""
    empty = {"session_id": "", "root_session_id": "", "messages": [], "preview": ""}
    db = home / "state.db"
    cap = max(1, min(128, limit))
    chain: tuple[str, ...] = ()
    newest: list[dict] = []
    if db.is_file() and not db.is_symlink():
        uri = f"file:{quote(str(db))}?mode=ro"
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=1.0)
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA busy_timeout = 1000")
            chain = _session_chain(conn)
            if chain:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
                dk = "display_kind" if "display_kind" in cols else "NULL"
                dm = "display_metadata" if "display_metadata" in cols else "NULL"
                clauses = ["session_id = ?", "role IN ('user', 'assistant')"]
                if "active" in cols:
                    clauses.append("active = 1")
                if "_compressed_summary" in cols:
                    clauses.append("_compressed_summary = 0")
                sql = (
                    f"SELECT id, role, content, timestamp, {dk}, {dm} FROM messages "
                    f"WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT ? OFFSET ?"
                )
                later: dict[tuple[float, str, str], int] = {}
                for sid in reversed(chain):
                    segment: dict[tuple[float, str, str], int] = {}
                    offset = 0
                    while len(newest) < cap:
                        page_size = min(100, max(cap - len(newest), 24))
                        rows = conn.execute(sql, (sid, page_size, offset)).fetchall()
                        if not rows:
                            break
                        for row_id, role, content, ts, display_kind, display_metadata in rows:
                            raw_text = _extract_content_text(content)
                            text = clean_display_text(role, raw_text, display_kind)
                            if not text.strip():
                                continue
                            ts_val = float(ts) if ts is not None else 0.0
                            item = {
                                "id": str(int(row_id)),
                                "row_id": int(row_id),
                                "role": role,
                                "text": text,
                                "timestamp": ts_val,
                                "message_id": str(int(row_id)),
                            }
                            if meta := _parse_reply_metadata(display_metadata):
                                item["display_metadata"] = meta
                            key = (ts_val, role, text)
                            position = later.pop(key, len(newest))
                            if position == len(newest):
                                newest.append(item)
                            else:
                                newest[position] = item
                            segment[key] = position
                            if len(newest) == cap:
                                break
                        if len(rows) < page_size:
                            break
                        offset += len(rows)
                    later.update(segment)
                    if len(newest) == cap:
                        break
        except sqlite3.Error:
            chain = ()
            newest = []
        finally:
            if conn is not None:
                conn.close()
    messages = newest[::-1]
    if not messages:
        messages = _welcome_message(home)
        if not messages:
            return empty
    return {
        "session_id": chain[-1] if chain else "",
        "root_session_id": chain[0] if chain else "",
        "messages": messages,
        "preview": plain_preview(messages[-1]["text"]) if messages else "",
    }


def bootstrap_histories(home: Path, limit: int = 30) -> dict:
    """In-process read-only preload for all bots, owned strictly by the default profile."""
    if profile_name(home) != "default":
        raise PermissionError("Bootstrap is only available on the default profile")
    cap = max(1, min(80, limit))
    bots: dict[str, dict] = {}
    for entry in list_bots(home):
        slug = entry["slug"]
        try:
            target = bot_home(home, slug)
        except (LookupError, ValueError):
            continue
        bots[slug] = read_sqlite_history(target, cap)
    return {"bots": bots}


def read_history(sessions: SessionReader, limit: int, *, home: Path | None = None) -> dict:
    empty = {"session_id": "", "root_session_id": "", "messages": [], "preview": ""}
    sid = ""
    chain: tuple[str, ...] = ()
    messages: list[dict] = []
    try:
        sid = find_chat(sessions)
        if sid:
            chain = sessions.lineage(sid) or (sid,)
            messages = messages_for_chat(sessions, chain, max(1, min(128, limit)))
    except RuntimeError:  # Includes SDK SessionStoreError while a new profile has no available store.
        sid = ""
        messages = []
    if not messages:
        messages = _welcome_message(home)
        if not messages:
            return empty
    return {
        "session_id": chain[-1] if chain else "",
        "root_session_id": chain[0] if chain else "",
        "messages": messages,
        "preview": plain_preview(messages[-1]["text"]) if messages else "",
    }


class PinInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=12000)
    message_id: str = ""
    author: str = "assistant"


def mount(api: APIRouter, dashboard: DashboardServices):
    @api.get("/chat/history")
    def history(response: Response, limit: int = 80):
        response.headers["Cache-Control"] = "private, no-store"
        return read_history(dashboard.services.sessions, limit, home=dashboard.services.profile_home)

    @api.get("/chat/bootstrap")
    def bootstrap(response: Response, limit: int = 30):
        response.headers["Cache-Control"] = "private, no-store"
        try:
            return bootstrap_histories(dashboard.services.profile_home, limit)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @api.get("/chat/pins")
    def pins():
        return Pins(dashboard.services.profile_home).list()

    @api.post("/chat/pins")
    def add_pin(body: PinInput):
        return Pins(dashboard.services.profile_home).pin(
            body.content,
            message_id=body.message_id,
            author="user" if body.author == "user" else "assistant",
            pinned_by="user",
        )

    @api.delete("/chat/pins/{key}")
    def remove_pin(key: str):
        return Pins(dashboard.services.profile_home).unpin(key)
