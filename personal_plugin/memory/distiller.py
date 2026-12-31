"""Incremental extraction for one serving profile, shared by idle, turn and dashboard runs."""

import hashlib
import logging
import threading
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hermes_sdk.services import LlmService, Services, SessionReader

from ..bot_chat import find_chat, messages_for_chat
from ..redact import redact_text
from ..storage import instant, profile_name, shared_root, stamp
from .distill_plan import DISTILL_SCHEMA, Extraction
from .distill_state import DistillState, claim, counts, receipt, status
from .shared_core import SharedCore

__all__ = ["DISTILL_SCHEMA", "distill_bot", "prune_stale", "record_turn"]
_LOG = logging.getLogger(__name__)


@dataclass
class _Trigger:
    turns: list[datetime] = field(default_factory=list)
    eligible: datetime | None = None
    checking: bool = False


_TURNS: dict[Path, _Trigger] = {}
_LOCK = threading.Lock()
_COOLDOWN = timedelta(minutes=15)


def prune_stale(shared_root, profile_home, now):
    return SharedCore(shared_root).prune(now)


def _legacy(home, cursors):
    folder = home / "memories"
    if folder.is_symlink():
        return []
    digest = hashlib.sha256()
    files = {}
    for name in ("USER.md", "MEMORY.md"):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        digest.update(name.encode() + hashlib.sha256(data).digest())
        files[name] = data
    value = digest.hexdigest()
    previous = cursors.get("legacy_memories", {})
    offset = previous.get("offset", 0) if previous.get("sha256") == value else 0
    if offset is None:
        return []
    material = []
    more = False
    for name, data in files.items():
        text = redact_text(data.decode("utf-8", errors="replace")).strip()
        chunk = text[offset : offset + 8000]
        if chunk.strip():
            material.append(f"{name}\n{chunk}")
        more |= len(text) > offset + 8000
    cursors["legacy_memories"] = {"sha256": value, "offset": offset + 8000 if more else None}
    return material


def _dialogue(sessions, cursors):
    sid = find_chat(sessions)
    if not sid:
        return []
    chain = sessions.lineage(sid) or (sid,)
    rows = messages_for_chat(sessions, chain, 30, skip_noise=True)
    if not rows:
        return []
    previous = cursors.get("bot_chat", {})
    last = rows[-1]
    cursors["bot_chat"] = dict(
        session_id=chain[-1], root=chain[0], message_id=last["message_id"], timestamp=last["timestamp"]
    )
    if previous.get("root") == chain[0]:
        index = next(
            (
                i
                for i, row in enumerate(rows)
                if row["message_id"] and row["message_id"] == previous["message_id"]
            ),
            None,
        )
        if index is not None:
            rows = rows[index + 1 :]
        else:
            # A rotated segment may retain the timestamp but assign fresh message IDs.
            rows = [row for row in rows if row["timestamp"] > previous["timestamp"]]
    remaining = 10000
    dialogue = []
    for row in reversed(rows):
        at = datetime.fromtimestamp(row["timestamp"], UTC).isoformat()
        line = f"{at} {row['role']}: {redact_text(row['text'])}"
        dialogue.append(line[:remaining])
        remaining -= len(line) + 1
        if remaining <= 0:
            break
    return dialogue[::-1]


def distill_bot(profile_home: Path, sessions: SessionReader, llm: LlmService, *, force=False, now=None):
    home = Path(profile_home)
    bot = profile_name(home)
    current = instant(now)
    state = DistillState(shared_root(home))
    changes = counts()
    with claim(home) as acquired:
        if not acquired:
            return receipt(bot, stamp(current), "skipped", "正在提炼")
        try:
            changes["pruned"] = prune_stale(shared_root(home), home, current)
            cursors = state.cursors(bot)
            material = _legacy(home, cursors) + _dialogue(sessions, cursors)
            if not material and not force:
                result = receipt(bot, stamp(current), "skipped", "无新增内容", changes)
            else:
                extraction = Extraction(home, current)
                plan = extraction.extract(llm, material or ["No new material. Return empty arrays."])
                if material:
                    extraction.apply(plan, changes)
                summary = f"更新 {sum(changes.values()) - changes['pruned']} 条，清理 {changes['pruned']} 条"
                result = receipt(bot, stamp(current), "ok", summary, changes)
        except Exception as exc:
            # Provider and schema exceptions may echo the entire input. Only retain the class.
            error = redact_text(type(exc).__name__)
            result = receipt(bot, stamp(current), "error", "提炼失败，将自动重试", changes, error)
            cursors = {}
        return state.finish(result, cursors)


def _after_turn(services, home, trigger):
    try:
        if services.profile_home != home:
            raise RuntimeError("Profile changed")
        last = status(home)["last_run_at"]
        with _LOCK:
            if last:
                # An idle run or a dashboard request may have consumed some of these turns.
                at = instant(last)
                trigger.eligible = at + _COOLDOWN
                trigger.turns = [t for t in trigger.turns if t > at]
                if len(trigger.turns) < 3 or instant() < trigger.eligible:
                    return
            trigger.turns.clear()
            trigger.eligible = instant() + _COOLDOWN
        distill_bot(home, services.sessions, services.llm)
    except Exception:
        _LOG.warning("Memory distillation worker unavailable")
    finally:
        with _LOCK:
            trigger.checking = False


def record_turn(services: Services):
    home = services.profile_home
    now = instant()
    with _LOCK:
        trigger = _TURNS.setdefault(home, _Trigger())
        trigger.turns = [*trigger.turns[-2:], now]
        if len(trigger.turns) < 3 or trigger.checking or (trigger.eligible and now < trigger.eligible):
            return
        trigger.checking = True
    # Host services resolve the current profile via context variables, including in child threads.
    try:
        threading.Thread(
            target=copy_context().run,
            args=(_after_turn, services, home, trigger),
            name="personal-memory-distill",
            daemon=True,
        ).start()
    except RuntimeError:
        with _LOCK:
            trigger.checking = False
        _LOG.warning("Could not start memory distillation worker")
