"""Read the selected profile's stored Bot Chat without opening a live agent."""

import re

from fastapi import APIRouter, Response
from hermes_sdk.services import DashboardServices, SessionReader

from ..bot_chat import find_chat, messages_for_chat


def plain_preview(text: str) -> str:
    text = re.sub(r'MEDIA:(?:"[^"\n]+"|[^\s`]+)', '', text)
    text = re.sub(r'!?\[([^\]\n]*)\]\([^\n)]*\)', r'\1', text)
    text = re.sub(r'(?m)^\s*(?:```[^\n]*|---+\s*$|(?:#{1,6}|>+|[-*+]|\d+[.)])\s+)', '', text)
    text = re.sub(r'`+|\*+|__+|~~+', '', text)
    return " ".join(text.split())[:160]


def read_history(sessions: SessionReader, limit: int) -> dict:
    empty = {"session_id": "", "root_session_id": "", "messages": [], "preview": ""}
    try:
        sid = find_chat(sessions)
        if not sid:
            return empty
        chain = sessions.lineage(sid) or (sid,)
        messages = messages_for_chat(sessions, chain, max(1, min(128, limit)))
    except RuntimeError:  # Includes SDK SessionStoreError while a new profile has no available store.
        return empty
    return {
        "session_id": chain[-1],
        "root_session_id": chain[0],
        "messages": messages,
        "preview": plain_preview(messages[-1]["text"]) if messages else "",
    }


def mount(api: APIRouter, dashboard: DashboardServices):
    @api.get("/chat/history")
    def history(response: Response, limit: int = 80):
        response.headers["Cache-Control"] = "private, no-store"
        return read_history(dashboard.services.sessions, limit)
