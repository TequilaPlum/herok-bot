"""Bound each part of a handoff so a long goal cannot crowd out the artifacts."""

from ..redact import clean, redact_text


def pointers(artifacts):
    entries = artifacts.splitlines() if isinstance(artifacts, str) else artifacts
    return [redact_text(item.strip()) for item in entries if item.strip()]


def build_context_brief(goal, known_facts="", artifacts=(), max_chars=600):
    facts = known_facts if isinstance(known_facts, str) else "\n".join(known_facts)
    parts = [("目标", clean(goal)), ("事实", redact_text(facts)), ("文件", "\n".join(pointers(artifacts)))]
    parts = [(label, text) for label, text in parts if text]
    limit = max(0, min(max_chars, 600))
    available = max(0, limit - sum(len(label) + 2 for label, _ in parts) + 1)
    sizes = {}
    for index, (label, text) in enumerate(sorted(parts, key=lambda p: len(p[1]))):
        sizes[label] = min(len(text), available // (len(parts) - index))
        available -= sizes[label]
    return "\n".join(f"{label}：{text[: sizes[label]]}" for label, text in parts)[:limit]
