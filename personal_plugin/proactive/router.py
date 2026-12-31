"""Deterministic priority and notification policy for team, cron and external signals."""

import re
from dataclasses import dataclass
from typing import Literal
from zoneinfo import ZoneInfo

from ..memory.event_bus import EventBus, addressed
from ..memory.shared_core import SharedCore
from ..redact import redact_text, safe_labels
from ..storage import fingerprint, instant, labels
from .inbox import Center
from .push import send_push


@dataclass(frozen=True)
class RoutingDecision:
    route: Literal["suppressed", "inbox", "urgent"]
    reason: str
    matched_event_ids: list[int]
    bypass_quiet_hours: bool
    fingerprint: str
    item_id: int | None
    push_status: str


def _matches(signal, event):
    tags = {tag.casefold() for tag in signal["tags"]}
    text = (signal["title"] + " " + signal["body"]).casefold()
    words = [event.get("topic") or event.get("title"), *event.get("tags", event.get("target_tags", []))]
    return any(word.casefold() in tags or word.casefold() in text for word in words if word)


def _silent(settings, now):
    start, end = settings["start_hour"], settings["end_hour"]
    hour = now.astimezone(ZoneInfo(settings["timezone"])).hour
    quiet = start <= hour < end if start <= end else hour >= start or hour < end
    until = settings["snooze_until"]
    return quiet or bool(until and now < instant(until))


def _classify(signal, settings, matches, recent):
    body = signal["body"].strip().casefold()
    severity = signal.get("severity", "normal")
    if (
        signal.get("is_error")
        or severity in ("error", "failed", "failure")
        or re.search(
            r"^(?:error|failed|failure|exception)\b|(?:任务失败|执行异常|运行失败)", body, re.IGNORECASE
        )
    ):
        return "urgent", "failure"
    if severity == "urgent" or re.match(r"^(?:\[urgent\]|urgent\b|紧急)", body):
        return "urgent", "urgent"
    if matches:
        return "urgent", "imminent_event"
    if any(item["importance"] == "urgent" for item in recent):
        return "urgent", "urgent_team_event"
    if signal["bot"] in settings["muted_bots"] or any(
        topic.casefold() in (signal["title"] + " " + body).casefold() or topic in signal["tags"]
        for topic in settings["muted_topics"]
    ):
        return "suppressed", "muted"
    if re.fullmatch(
        r"(?:no (?:changes?|updates?)|unchanged|nothing new|ok|heartbeat_ok|\[silent\]|无变化|暂无更新|无更新|无新增)?[。.! ]*",
        body,
    ):
        return "suppressed", "unchanged"
    return "inbox", "related_team_event" if recent else "update"


def evaluate_signal(shared_root, signal, *, now=None, sender=None):
    moment = instant(now)
    center = Center(shared_root)
    settings = center.preferences()
    item = {**signal, "tags": safe_labels(labels(signal.get("tags", ())))}
    for field in ("title", "body", "source", "bot"):
        item[field] = redact_text(signal.get(field, "")).strip()
    fp = fingerprint(item["source"], item["bot"], item["title"], item["body"], item["tags"])
    matches = [e for e in SharedCore(shared_root).upcoming(moment, 48) if _matches(item, e)]
    recent = [
        e
        for e in EventBus(shared_root).recent(moment)
        if e["id"] != item.get("event_id") and addressed(e, item["bot"], item["tags"]) and _matches(item, e)
    ]
    route, reason = _classify(item, settings, matches, recent)
    push = route == "urgent" or not _silent(settings, moment)
    route, reason, key = center.log(item, route, reason, fp, moment, push)
    status = "silent"
    if key and push:
        status = send_push(
            shared_root,
            {"title": item["title"], "body": item["body"][:400], "route": route, "id": key},
            sender=sender,
        )["status"]
        center.push_result(key, status)
    return RoutingDecision(
        route, reason, [e["id"] for e in matches + recent], route == "urgent", fp, key, status
    )
