"""Canonical Bot Chat discovery and display rows across compression segments."""

import re

from hermes_sdk.services import SessionMessage, SessionReader

_NOISE = re.compile(r"^(?:\[?(?:heartbeat|cron|webhook)(?:_ok)?(?:\b|_)|\[scheduled job\])", re.IGNORECASE)


def find_chat(sessions: SessionReader) -> str:
    for offset in range(0, 500, 100):
        page = sessions.list(
            limit=100, offset=offset, exclude_sources=("cron", "webhook"), include_hidden=True
        )
        for item in page:
            if item.title == "Bot Chat" and item.source not in ("cron", "webhook", "heartbeat"):
                return item.session_id
        if len(page) < 100:
            break
    return ""


_SUMMARY = ("[CONTEXT COMPACTION", "[CONTEXT SUMMARY]:")
_TRIGGERS = (
    *_SUMMARY,
    '[Cronjob "',
    "[IMPORTANT: Background process ",
    "Background Process Finished:",
)
_TRIGGER_PATTERNS = (
    re.compile(r"^【[^】]{1,24}(?:日报|巡检|异常|告警)】"),
    re.compile(r"^以下是(?:最新|今日|[^\n：:]{1,20}最新).{0,24}(?:简报|观测数据|报告)"),
)


def is_synthetic_trigger(role: str, text: str) -> bool:
    text = text.lstrip()
    return role == "user" and (
        text.startswith(_TRIGGERS)
        or (text.startswith("[Cronjob ") and "scheduled job, not the user" in text)
        or any(pattern.match(text) for pattern in _TRIGGER_PATTERNS)
    )


def clean_display_text(role: str, text: str, display_kind: str | None = None) -> str:
    if role not in ("user", "assistant"):
        return ""
    if display_kind == "hidden":
        return ""
    if role == "user" and display_kind and display_kind != "user":
        return ""
    # The SDK display view still includes model handoffs. A carrier can end with a real user ask.
    if role == "user" and text.lstrip().startswith(_SUMMARY):
        marker = "--- END OF CONTEXT SUMMARY — respond to the message below, not the summary above ---"
        text = text.partition(marker)[2].lstrip()
    return "" if is_synthetic_trigger(role, text) else text


def _display_text(row: SessionMessage) -> str:
    return clean_display_text(row.role, row.text)


def messages_for_chat(
    sessions: SessionReader, chain: tuple[str, ...], limit: int, *, skip_noise=False
) -> list[dict]:
    newest: list[dict] = []
    later: dict[tuple[float, str, str], int] = {}
    for sid in reversed(chain):
        segment = {}
        offset = 0
        while len(newest) < limit:
            # SDK windows count raw rows (including tools) and are capped at 100.
            size = min(100, max(limit - len(newest), 16 if offset else 1))
            page = sessions.transcript(sid, limit=size, offset=offset, view="display")
            for row in reversed(page):
                text = _display_text(row)
                if not text.strip() or (skip_noise and _NOISE.match(text.strip())):
                    continue
                item = {
                    "id": row.message_id or f"{sid}:{row.timestamp}:{row.role}",
                    "role": row.role,
                    "text": text,
                    "timestamp": row.timestamp,
                    "message_id": row.message_id,
                }
                # A rotation copies the tail with fresh row IDs but preserves author and time.
                # Prefer the original ID for quotes. Never collapse repetitions in one segment.
                key = (row.timestamp, row.role, text)
                position = later.pop(key, len(newest))
                if position == len(newest):
                    newest.append(item)
                else:
                    newest[position] = item
                segment[key] = position
                if len(newest) == limit:
                    break
            if len(page) < size:
                break
            offset += len(page)
        later.update(segment)
        if len(newest) == limit:
            break
    return newest[::-1]
