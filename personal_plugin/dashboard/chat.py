"""Read the selected profile's stored Bot Chat without opening a live agent."""

import re
import time
from pathlib import Path

from fastapi import APIRouter, Response
from hermes_sdk.services import DashboardServices, SessionReader

from ..bot_chat import find_chat, messages_for_chat
from ..storage import private_root, profile_name
from ..studio.forge import read_blueprint


def plain_preview(text: str) -> str:
    text = re.sub(r'MEDIA:(?:"[^"\n]+"|[^\s`]+)', '', text)
    text = re.sub(r'!?\[([^\]\n]*)\]\([^\n)]*\)', r'\1', text)
    text = re.sub(r'(?m)^\s*(?:```[^\n]*|---+\s*$|(?:#{1,6}|>+|[-*+]|\d+[.)])\s+)', '', text)
    text = re.sub(r'`+|\*+|__+|~~+', '', text)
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
    return [{
        "id": welcome_id,
        "role": "assistant",
        "text": greeting,
        "timestamp": ts,
        "message_id": welcome_id,
    }]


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


def mount(api: APIRouter, dashboard: DashboardServices):
    @api.get("/chat/history")
    def history(response: Response, limit: int = 80):
        response.headers["Cache-Control"] = "private, no-store"
        return read_history(dashboard.services.sessions, limit, home=dashboard.services.profile_home)
