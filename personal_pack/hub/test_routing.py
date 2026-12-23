"""Behavioral contract tests for PA cron-to-inbox routing.

Exercises the real ``cron.scheduler_delivery`` + ``cron.delivery_queue`` +
``personal_pack.hub.inbox`` + ``personal_pack.hub.push`` stack against disposable
profile homes (never touching user homes or live services).
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from unittest import mock

import pytest

from agent.runtime_scope import bind_profile_scope
from bots import live_delivery as mailbox
from cron import delivery_queue, jobs as cron_jobs, scheduler_delivery as delivery
from personal_pack.hub import inbox, push, routing

FAKE_SECRET = "sk-" + "A" * 32


def _setup_pa_root(tmp_path: Path, *, profiles: tuple[str, ...] = ("study-assistant", "fitness-coach", "ai-briefing")) -> dict[str, Path]:
    root = (tmp_path / "pa-root").resolve()
    root.mkdir(parents=True, mode=0o700)
    data = root / "personal-data"
    data.mkdir(mode=0o700)
    (data / "assistant-v1").write_text("1\n", encoding="utf-8")
    (data / "enabled").touch()
    with inbox.database(root) as db:
        db.execute("INSERT INTO devices VALUES('https://web.push.apple.com/dev1', '{\"p256dh\":\"k\",\"auth\":\"a\"}')")
    homes: dict[str, Path] = {"root": root, "default": root}
    for name in profiles:
        home = root / "profiles" / name
        home.mkdir(parents=True)
        (home / "profile.yaml").write_text(f"name: {name}\n", encoding="utf-8")
        homes[name] = home
    return homes


def _install_fake_bot_chat(monkeypatch) -> list[dict]:
    admitted: list[dict] = []

    def fake_deliver(home, owner, message, *, delivery_id, notification_category="result"):
        record = {
            "status": "settled",
            "delivery_id": delivery_id,
            "profile_home": str(Path(home).resolve()),
            "message": message,
            "notification_category": notification_category,
            "reply": "ok",
        }
        admitted.append(record)
        return record

    monkeypatch.setattr(mailbox, "find_canonical_live_owner", lambda home: {"session_id": "bot"})
    monkeypatch.setattr(mailbox, "deliver_to_live_owner", fake_deliver)
    return admitted


def _with_profile(home: Path, fn):
    with bind_profile_scope(home):
        return fn()


# ── ordinary notifications -> inbox + push chain ─────────────────────────────


def test_ordinary_allowlisted_notifications_route_to_inbox_and_push_without_waking_bot_chat(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    owner_probe = mock.Mock(side_effect=AssertionError("Bot Chat owner must not be woken for ordinary inbox items"))
    monkeypatch.setattr(mailbox, "find_canonical_live_owner", owner_probe)

    cases = [
        (
            "study-assistant",
            {"id": "j-canvas", "name": "canvas-proactive-check", "execution_id": "exec-canvas-1"},
            "Canvas 动态：无新出分、无临近 DDL；CS101 上传了 Week 8 课件 Lecture_08.pdf。",
            "Canvas 动态",
            "normal",
        ),
        (
            "study-assistant",
            {"id": "j-ddl", "name": "canvas-daily-ddl", "execution_id": "exec-ddl-1"},
            "未来一周常规排期：下周五 CS301 Lab 4 提交，下周日阅读材料，目前时间充裕。",
            "今日截止提醒",
            "high",
        ),
        (
            "fitness-coach",
            {"id": "j-fit", "name": "weekly-fitness-review", "execution_id": "exec-fit-1"},
            "本周训练复盘：完成 4/5 次力量训练，总时长 185 分钟，下周继续渐进超负荷并保持拉伸。",
            "每周运动复盘",
            "low",
        ),
    ]

    for profile_name, job, body, expected_title, expected_priority in cases:
        err = _with_profile(homes[profile_name], lambda j=job, b=body: delivery._deliver_to_bot_chat(j, b, ""))
        assert err is None
        receipt = job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]
        assert receipt["status"] == "inbox"
        assert len(receipt["delivery_id"]) == 64
        assert not job.get("_notification_all_targets_suppressed")

    assert admitted == []
    owner_probe.assert_not_called()

    snap = inbox.snapshot(homes["root"])
    assert snap["unread"] == 3
    by_title = {item["title"]: item for item in snap["items"]}
    assert by_title["Canvas 动态"]["profile"] == "study-assistant"
    assert by_title["Canvas 动态"]["priority"] == "normal"
    assert by_title["今日截止提醒"]["profile"] == "study-assistant"
    assert by_title["今日截止提醒"]["priority"] == "high"
    assert by_title["每周运动复盘"]["profile"] == "fitness-coach"
    assert by_title["每周运动复盘"]["priority"] == "low"

    # Existing inbox.scan must remain compatible and not duplicate or remove routed items.
    inbox.scan(homes["root"], int(time.time()))
    assert inbox.snapshot(homes["root"])["unread"] == 3

    # Outbox feeds directly into personal_pack.hub.push.dispatch.
    sent_pushes: list[tuple[str, str]] = []

    def fake_push(root, endpoint, keys, item_id, prio, *, test=False, verify=False):
        sent_pushes.append((item_id, prio))
        return 201

    monkeypatch.setattr(push, "send", fake_push)
    push.dispatch(homes["root"], int(time.time()) + 10)
    assert len(sent_pushes) == 3
    with inbox.database(homes["root"]) as db:
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


# ── urgent / anomaly / risk / attachments / failure -> Bot Chat ──────────────


@pytest.mark.parametrize(
    ("profile_name", "job_name", "content", "expected_reason"),
    [
        ("study-assistant", "canvas-proactive-check", "CS101 期中考试安排已公布，请确认考场与时间。", "urgent_exam"),
        ("study-assistant", "canvas-proactive-check", "Canvas 上 CS201 发布改课通知，周三课程改至周五。", "urgent_exam"),
        ("study-assistant", "canvas-daily-ddl", "紧急提醒：CS301 Lab 3 今天 23:59 截止，仅剩 5 小时！", "urgent_ddl"),
        ("study-assistant", "canvas-daily-ddl", "提醒：CS201 Homework 2 明天上午截止，请尽快提交。", "urgent_ddl"),
        ("study-assistant", "canvas-daily-ddl", "注意：CS101 Quiz 1 已逾期未提交。", "urgent_ddl"),
        ("study-assistant", "canvas-proactive-check", "CS301 Quiz 2 已出分，得分 54/100（低于 60%），建议复盘。", "grade_change"),
        ("study-assistant", "canvas-proactive-check", "Canvas 抓取失败：登录态 Cookie 已过期，请重新登录。", "anomaly"),
        ("study-assistant", "canvas-proactive-check", "CS101 作业状态不确定，疑似漏报，请手动确认。", "unclear_risk"),
        ("fitness-coach", "weekly-fitness-review", "本周复盘发现右肩持续疼痛与过度训练预警，建议停练评估。", "anomaly"),
        ("study-assistant", "canvas-proactive-check", "课件已整理完毕。\nMEDIA:/tmp/lecture_summary.md", "has_attachment"),
        ("study-assistant", "canvas-proactive-check", '{"status":"unknown","items":[]}', "structured_raw_payload"),
        ("study-assistant", "canvas-proactive-check", "ok", "ambiguous_short_payload"),
        ("study-assistant", "canvas-proactive-check", "无新增公告，但 CS301 Quiz 2 已出分（52/100）。", "grade_change"),
        ("study-assistant", "canvas-proactive-check", "Canvas 巡检完成：无新增公告，但登录失效报错。", "anomaly"),
    ],
)
def test_urgent_anomaly_risk_and_attachments_stay_on_bot_chat(
    tmp_path, monkeypatch, profile_name, job_name, content, expected_reason
):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    job = {"id": "j-urgent", "name": job_name, "execution_id": "exec-urgent-1"}

    decision = routing.classify_notification(job, content)
    assert decision.route == "bot_chat"
    assert decision.reason == expected_reason

    err = _with_profile(homes[profile_name], lambda: delivery._deliver_to_bot_chat(job, content, ""))
    assert err is None
    assert len(admitted) == 1
    assert content in admitted[0]["message"]
    assert job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]["status"] == "settled"
    assert inbox.snapshot(homes["root"])["unread"] == 0


def test_for_failure_never_routed_to_inbox(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    monkeypatch.setattr("gateway.warning_notifications.warning_notifications_enabled", lambda *a, **k: True)
    job = {"id": "j-fail", "name": "weekly-fitness-review", "execution_id": "exec-fail-1"}

    err = _with_profile(
        homes["fitness-coach"],
        lambda: delivery._deliver_to_bot_chat(job, "本周训练复盘正常完成，无特殊情况。", "", for_failure=True),
    )
    assert err is None
    assert len(admitted) == 1
    assert admitted[0]["notification_category"] == "diagnostic"
    assert inbox.snapshot(homes["root"])["unread"] == 0


# ── explicit no-change short reports -> silent suppression ───────────────────


@pytest.mark.parametrize(
    ("profile_name", "job_name", "content"),
    [
        ("study-assistant", "canvas-proactive-check", "Canvas 巡检完成：无新增公告、无临近 DDL、无新出分。"),
        ("study-assistant", "canvas-proactive-check", "今日 Canvas 暂无变化。"),
        ("study-assistant", "canvas-daily-ddl", "今日无截止作业，暂无临近 DDL。"),
        ("fitness-coach", "weekly-fitness-review", "本周无新增训练数据，暂无变化。"),
        ("study-assistant", "canvas-proactive-check", "has_updates=false，本次无实质变化。"),
    ],
)
def test_explicit_no_change_short_reports_suppress_silently(tmp_path, monkeypatch, profile_name, job_name, content):
    homes = _setup_pa_root(tmp_path)
    owner_probe = mock.Mock(side_effect=AssertionError("Silent no-change report must not wake Bot Chat"))
    monkeypatch.setattr(mailbox, "find_canonical_live_owner", owner_probe)
    job = {"id": "j-silent", "name": job_name, "execution_id": "exec-silent-1"}

    err = _with_profile(homes[profile_name], lambda: delivery._deliver_to_bot_chat(job, content, ""))
    assert err is None
    assert job["_notification_all_targets_suppressed"] is True
    assert job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]["status"] == "suppressed"
    owner_probe.assert_not_called()
    assert inbox.snapshot(homes["root"])["unread"] == 0
    with inbox.database(homes["root"]) as db:
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 0


def test_delivery_queue_records_honest_suppressed_and_delivered_outcomes(tmp_path, monkeypatch):
    """End-to-end check through cron.delivery_queue.drain + _deliver_result."""
    homes = _setup_pa_root(tmp_path)
    study_home = homes["study-assistant"]
    owner_probe = mock.Mock(side_effect=AssertionError("Must not wake Bot Chat"))
    monkeypatch.setattr(mailbox, "find_canonical_live_owner", owner_probe)
    monkeypatch.setattr(delivery._sched, "load_config", dict)
    monkeypatch.setattr("gateway.config.load_gateway_config", lambda: None)
    monkeypatch.setattr(cron_jobs, "update_job", lambda *a, **k: None)
    monkeypatch.delenv("_HERMES_CRON_EXTERNAL_WORKER", raising=False)

    def run_in_study():
        silent_job = {"id": "j1", "name": "canvas-proactive-check", "deliver": "bot-chat", "execution_id": "q-silent"}
        inbox_job = {"id": "j1", "name": "canvas-proactive-check", "deliver": "bot-chat", "execution_id": "q-inbox"}
        delivery_queue.enqueue("q-silent", silent_job, "Canvas 巡检完成：无新增公告、无临近 DDL、无新出分。")
        delivery_queue.enqueue("q-inbox", inbox_job, "Canvas 动态：CS101 新增 Week 9 课件 Lecture_09.pdf。")
        drained = delivery_queue.drain(
            lambda j, text, for_failure: delivery._deliver_result(j, text, for_failure=for_failure),
            limit=10,
        )
        assert drained == 2
        return delivery_queue.get_status("q-silent"), delivery_queue.get_status("q-inbox")

    silent_row, inbox_row = _with_profile(study_home, run_in_study)
    assert silent_row["status"] == "suppressed"
    assert inbox_row["status"] == "delivered"
    snap = inbox.snapshot(homes["root"])
    assert snap["unread"] == 1
    assert "Lecture_09.pdf" in snap["items"][0]["body"]


# ── allowlist & morning-ai-podcast boundary ──────────────────────────────────


@pytest.mark.parametrize(
    ("profile_name", "job_name", "content"),
    [
        ("ai-briefing", "morning-ai-podcast", "早安！今日 AI 晨间播客：[今日必看] 新模型发布 https://example.com/a"),
        ("ai-briefing", "morning-ai-podcast", "早安！今日播客音频已就绪。\nMEDIA:/tmp/podcast.mp3"),
        ("ai-briefing", "morning-ai-podcast", "今日无新动态，暂无变化。"),
        ("study-assistant", "offer-daily-radar", "本周求职跟进：暂无面试安排，常规更新。"),
        ("fitness-coach", "evening-fitness-checkin", "晚上打卡：今天练了什么？"),
        ("study-assistant", "custom-user-routine", "普通通知：自定义任务已完成常规检查。"),
    ],
)
def test_non_allowlisted_jobs_including_morning_podcast_stay_on_bot_chat(
    tmp_path, monkeypatch, profile_name, job_name, content
):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    job = {"id": "j-other", "name": job_name, "execution_id": "exec-other-1"}

    err = _with_profile(homes[profile_name], lambda: delivery._deliver_to_bot_chat(job, content, ""))
    assert err is None
    assert len(admitted) == 1
    assert content in admitted[0]["message"]
    assert inbox.snapshot(homes["root"])["unread"] == 0


# ── isolation, profile scope, and activation gates ───────────────────────────


def test_cross_profile_delivery_never_intercepted(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    monkeypatch.setattr("hermes_cli.profiles.get_profile_dir", lambda name: homes[name])
    job = {"id": "j-cross", "name": "canvas-proactive-check", "execution_id": "exec-cross-1"}
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"

    # study-assistant delivering to bot-chat:default -> cross-profile -> Bot Chat
    err = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, "default"))
    assert err is None
    assert len(admitted) == 1
    assert admitted[0]["profile_home"] == str(homes["default"])
    assert inbox.snapshot(homes["root"])["unread"] == 0

    # default delivering to bot-chat:study-assistant -> cross-profile -> Bot Chat
    job2 = {"id": "j-cross-2", "name": "canvas-proactive-check", "execution_id": "exec-cross-2"}
    err2 = _with_profile(homes["default"], lambda: delivery._deliver_to_bot_chat(job2, body, "study-assistant"))
    assert err2 is None
    assert len(admitted) == 2
    assert admitted[1]["profile_home"] == str(homes["study-assistant"])
    assert inbox.snapshot(homes["root"])["unread"] == 0


def test_requires_assistant_v1_marker_and_real_initialized_inbox(tmp_path, monkeypatch):
    admitted = _install_fake_bot_chat(monkeypatch)
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"

    # Case 1: missing assistant-v1 marker
    homes1 = _setup_pa_root(tmp_path / "no-marker")
    (homes1["root"] / "personal-data" / "assistant-v1").unlink()
    job1 = {"id": "j1", "name": "canvas-proactive-check", "execution_id": "e1"}
    assert _with_profile(homes1["study-assistant"], lambda: delivery._deliver_to_bot_chat(job1, body, "")) is None
    assert len(admitted) == 1
    assert inbox.snapshot(homes1["root"])["unread"] == 0

    # Case 2: missing personal-data/enabled (UI & push service inactive)
    homes2 = _setup_pa_root(tmp_path / "no-enabled")
    (homes2["root"] / "personal-data" / "enabled").unlink()
    job2 = {"id": "j2", "name": "canvas-proactive-check", "execution_id": "e2"}
    assert _with_profile(homes2["study-assistant"], lambda: delivery._deliver_to_bot_chat(job2, body, "")) is None
    assert len(admitted) == 2
    assert inbox.snapshot(homes2["root"])["unread"] == 0

    # Case 3: missing center.sqlite3 (must fall back AND not create an orphan DB)
    homes3 = _setup_pa_root(tmp_path / "no-db")
    db_path = homes3["root"] / "personal-data" / "center.sqlite3"
    db_path.unlink()
    job3 = {"id": "j3", "name": "canvas-proactive-check", "execution_id": "e3"}
    assert _with_profile(homes3["study-assistant"], lambda: delivery._deliver_to_bot_chat(job3, body, "")) is None
    assert len(admitted) == 3
    assert not db_path.exists()

    # Case 4: empty 0-byte uninitialized center.sqlite3
    db_path.touch()
    job4 = {"id": "j4", "name": "canvas-proactive-check", "execution_id": "e4"}
    assert _with_profile(homes3["study-assistant"], lambda: delivery._deliver_to_bot_chat(job4, body, "")) is None
    assert len(admitted) == 4
    assert db_path.stat().st_size == 0

    # Case 5: symlinked assistant-v1 marker rejected
    homes5 = _setup_pa_root(tmp_path / "symlink-marker")
    real_file = tmp_path / "outside-flag"
    real_file.write_text("1\n", encoding="utf-8")
    marker = homes5["root"] / "personal-data" / "assistant-v1"
    marker.unlink()
    marker.symlink_to(real_file)
    job5 = {"id": "j5", "name": "canvas-proactive-check", "execution_id": "e5"}
    assert _with_profile(homes5["study-assistant"], lambda: delivery._deliver_to_bot_chat(job5, body, "")) is None
    assert len(admitted) == 5
    assert inbox.snapshot(homes5["root"])["unread"] == 0


# ── retries, dedup, receipt consistency, failure fallback, and scrub ─────────


def test_retry_idempotency_and_window_dedupe(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    monkeypatch.setattr(
        mailbox, "find_canonical_live_owner", mock.Mock(side_effect=AssertionError("must not wake Bot Chat"))
    )
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"

    # Same execution_id retried twice -> single item, count stays 1, single outbox entry.
    job = {"id": "j-retry", "name": "canvas-proactive-check", "execution_id": "exec-same"}
    assert _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, "")) is None
    first_receipt = dict(job["_bot_chat_delivery_receipts"]["bot-chat:(own)"])
    assert _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(dict(job), body, "")) is None
    snap = inbox.snapshot(homes["root"])
    assert len(snap["items"]) == 1
    assert snap["items"][0]["count"] == 1
    with inbox.database(homes["root"]) as db:
        assert db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] == 1
        assert db.execute(
            "SELECT 1 FROM seen WHERE profile=? AND receipt=?",
            ("study-assistant", first_receipt["delivery_id"]),
        ).fetchone()

    # Different execution_id with identical body within 30m -> merged (count == 2), still 1 item.
    job_next = {"id": "j-retry", "name": "canvas-proactive-check", "execution_id": "exec-next"}
    assert _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job_next, body, "")) is None
    snap2 = inbox.snapshot(homes["root"])
    assert len(snap2["items"]) == 1
    assert snap2["items"][0]["count"] == 2


def test_inbox_failure_falls_back_to_bot_chat_and_preserves_park_retry_semantics(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"

    # Simulate inbox SQLite lock failure while Bot Chat authority is also down -> must park for retry!
    def locked_db(_root):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(inbox, "database", locked_db)
    monkeypatch.setattr(
        mailbox,
        "find_canonical_live_owner",
        mock.Mock(side_effect=ValueError("profile authority is not ready")),
    )
    job = {"id": "j-park", "name": "canvas-proactive-check", "execution_id": "exec-park-1"}
    outcome = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, ""))
    assert outcome is not None and "queued" in outcome
    receipt = job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]
    assert receipt["status"] == "queued"
    pending_file = homes["study-assistant"] / "cron" / "bot_chat_pending" / f"{receipt['delivery_id']}.json"
    assert pending_file.is_file()

    # Even after inbox recovers, retrying the same already-parked execution_id must NOT split-brain into inbox.
    monkeypatch.undo()
    admitted = _install_fake_bot_chat(monkeypatch)
    outcome2 = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(dict(job), body, ""))
    assert outcome2 is None
    assert len(admitted) == 1
    assert inbox.snapshot(homes["root"])["unread"] == 0


def test_existing_bot_chat_receipt_prevents_split_brain_on_retry(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"
    job = {"id": "j-existing", "name": "canvas-proactive-check", "execution_id": "exec-existing-1"}
    message = delivery.bot_chat_message(job, body)

    # First run failed inbox (corrupted DB) and admitted to Bot Chat with a real on-disk receipt.
    db_path = homes["root"] / "personal-data" / "center.sqlite3"
    saved_bytes = db_path.read_bytes()
    db_path.write_bytes(b"not a sqlite db")

    def admit_and_write(home, owner, msg, *, delivery_id, notification_category="result"):
        record = {
            "status": "queued",
            "delivery_id": delivery_id,
            "message": msg,
            "notification_category": notification_category,
        }
        box = Path(home) / "runtime" / mailbox.DELIVERY_DIR_NAME
        box.mkdir(parents=True, exist_ok=True)
        (box / f"{delivery_id}.json").write_text(json.dumps(record), encoding="utf-8")
        return record

    monkeypatch.setattr(mailbox, "find_canonical_live_owner", lambda home: {"session_id": "bot"})
    monkeypatch.setattr(mailbox, "deliver_to_live_owner", admit_and_write)
    first = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, ""))
    assert first and "queued" in first

    # Now center.sqlite3 is restored: retrying the same execution_id reads the existing Bot Chat receipt.
    db_path.write_bytes(saved_bytes)
    monkeypatch.setattr(
        mailbox, "find_canonical_live_owner", mock.Mock(side_effect=AssertionError("receipt must precede discovery"))
    )
    second = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(dict(job), body, ""))
    assert second == first
    assert inbox.snapshot(homes["root"])["unread"] == 0
    assert message in json.loads(
        next((homes["study-assistant"] / "runtime" / mailbox.DELIVERY_DIR_NAME).glob("*.json")).read_text()
    )["message"]


def test_hook_exception_falls_back_to_bot_chat(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    admitted = _install_fake_bot_chat(monkeypatch)
    monkeypatch.setattr(routing, "maybe_route_bot_chat", mock.Mock(side_effect=RuntimeError("unexpected crash")))
    job = {"id": "j-exc", "name": "canvas-proactive-check", "execution_id": "exec-exc-1"}
    body = "Canvas 动态：CS101 上传了 Week 8 课件 Lecture_08.pdf。"

    err = _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, ""))
    assert err is None
    assert len(admitted) == 1
    assert inbox.snapshot(homes["root"])["unread"] == 0


def test_secret_scrubbing_and_redactor_failure_fallback(tmp_path, monkeypatch):
    homes = _setup_pa_root(tmp_path)
    body = f"Canvas 动态：CS101 上传了 Week 8 课件，附带测试凭据 {FAKE_SECRET}。"

    # Normal redaction scrubs the secret before writing to center.sqlite3.
    monkeypatch.setattr(
        mailbox, "find_canonical_live_owner", mock.Mock(side_effect=AssertionError("must route to inbox"))
    )
    job = {"id": "j-scrub", "name": "canvas-proactive-check", "execution_id": "exec-scrub-1"}
    assert _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job, body, "")) is None
    item, = inbox.snapshot(homes["root"])["items"]
    assert FAKE_SECRET not in item["body"]
    assert "Week 8" in item["body"]

    # If the redactor raises, routing fails closed and falls back to Bot Chat (which also fails closed).
    admitted = _install_fake_bot_chat(monkeypatch)
    monkeypatch.setattr("agent.redact.redact_sensitive_text", mock.Mock(side_effect=RuntimeError("redactor down")))
    job2 = {"id": "j-scrub-2", "name": "canvas-proactive-check", "execution_id": "exec-scrub-2"}
    assert _with_profile(homes["study-assistant"], lambda: delivery._deliver_to_bot_chat(job2, body, "")) is None
    assert len(admitted) == 1
    assert FAKE_SECRET not in admitted[0]["message"]
    assert "[REDACTED - redaction failed]" in admitted[0]["message"]
    assert len(inbox.snapshot(homes["root"])["items"]) == 1
