"""Behavioral tests for Canvas cron noise reduction and offline selective migration."""

from __future__ import annotations

import copy
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
from typing import Any

import pytest

from cron.jobs import load_jobs, use_cron_store
from cron.scheduler import _is_cron_silence_response
from personal_pack import bootstrap_bots
from personal_pack.assistant.quiet import (
    BOOTSTRAP_PROACTIVE_PROMPT,
    DAILY_DDL_NEW_CLAUSE,
    DAILY_DDL_OLD_CLAUSES,
    LEGACY_BOOTSTRAP_PROACTIVE_PROMPT,
    PROACTIVE_NEW_TAIL,
    PROACTIVE_OLD_TAIL,
    STANDALONE_NOTICE_SUFFIX,
    TARGET_DAILY_DDL,
    TARGET_PROACTIVE_CHECK,
    migrate_jobs_file,
)
from personal_pack.hub import inbox

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_store(
    tmp_path: Path,
    jobs: list[dict[str, Any]],
    *,
    extra_top: dict[str, Any] | None = None,
) -> Path:
    cron_dir = tmp_path / "study-assistant" / "cron"
    cron_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"jobs": jobs, "updated_at": "2026-12-14T00:00:00+00:00"}
    if extra_top:
        payload.update(extra_top)
    jobs_file = cron_dir / "jobs.json"
    jobs_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(jobs_file, 0o600)
    return jobs_file


def _prod_jobs() -> list[dict[str, Any]]:
    return [
        {
            "id": "job-proactive-1",
            "name": TARGET_PROACTIVE_CHECK,
            "schedule": {"kind": "cron", "expr": "30 9,19 * * *", "display": "30 9,19 * * *"},
            "deliver": "bot-chat",
            "enabled": True,
            "state": "scheduled",
            "timezone": "Asia/Hong_Kong",
            "next_run_at": "2026-12-15T11:30:00+00:00",
            "last_run_at": "2026-12-15T01:30:00+00:00",
            "last_status": "ok",
            "skills": ["pass-all-exam"],
            "model": "gemini-4-hydrogen",
            "origin": {"platform": "local", "chat_id": "secret-chat-42"},
            "custom_meta": {"courses": ["CS101", "CS201"]},
            "prompt": (
                "检查我的核心课程 Canvas 公告与出分（CANARY_PROACTIVE_SECRET_123）。\n"
                f"{PROACTIVE_OLD_TAIL}\n"
            ),
        },
        {
            "id": "job-ddl-2",
            "name": TARGET_DAILY_DDL,
            "schedule": {"kind": "cron", "expr": "0 8 * * *", "display": "0 8 * * *"},
            "deliver": "bot-chat",
            "enabled": True,
            "state": "scheduled",
            "timezone": "Asia/Hong_Kong",
            "next_run_at": "2026-12-16T00:00:00+00:00",
            "last_run_at": "2026-12-15T00:00:00+00:00",
            "repeat": {"times": None, "completed": 12},
            "prompt": (
                "扫描未来 72h 未交作业、0 分项、未发帖讨论与 3 天内考试（CANARY_DAILY_PREFIX_456）。"
                f"{DAILY_DDL_OLD_CLAUSES[0]}"
                "时间一律换算为 HKT（CANARY_DAILY_SUFFIX_457）。"
            ),
        },
        {
            "id": "job-other-3",
            "name": "private-CANARY_OTHER_JOB_789",
            "schedule": {"kind": "cron", "expr": "0 21 * * *", "display": "0 21 * * *"},
            "deliver": "bot-chat",
            "enabled": True,
            "prompt": "不要修改这条私密任务：CANARY_OTHER_PROMPT_888",
            "last_error": "CANARY_OTHER_ERROR_999",
        },
    ]


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
    return subprocess.run(
        [sys.executable, "-m", "personal_pack.assistant.quiet", *args],
        check=False, capture_output=True,
        text=True,
        env=env,
        timeout=15,
    )


def test_dry_run_is_default_read_only_and_leak_free(tmp_path):
    jobs_file = _make_store(tmp_path, _prod_jobs())
    before_bytes = jobs_file.read_bytes()
    before_stat = jobs_file.stat()

    proc = _run_cli(str(jobs_file))
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""

    data = json.loads(proc.stdout)
    assert data["mode"] == "dry-run"
    assert data["status"] == "would_update"
    assert data["applied"] is False
    assert data["targets"][TARGET_PROACTIVE_CHECK] == {"action": "update", "rule": "proactive_prod_tail"}
    assert data["targets"][TARGET_DAILY_DDL] == {"action": "update", "rule": "daily_ddl_prod_clause"}

    # Strictly read-only: no content change, no inode/mtime change, no lock or temp files created.
    assert jobs_file.read_bytes() == before_bytes
    after_stat = jobs_file.stat()
    assert (after_stat.st_ino, after_stat.st_mtime_ns) == (before_stat.st_ino, before_stat.st_mtime_ns)
    assert sorted(p.name for p in jobs_file.parent.iterdir()) == ["jobs.json"]

    # Zero content leakage in stdout or stderr.
    combined = proc.stdout + proc.stderr
    for secret in (
        "CANARY_PROACTIVE_SECRET_123",
        "CANARY_DAILY_PREFIX_456",
        "CANARY_DAILY_SUFFIX_457",
        "CANARY_OTHER_JOB_789",
        "CANARY_OTHER_PROMPT_888",
        "CANARY_OTHER_ERROR_999",
        "secret-chat-42",
        "job-proactive-1",
    ):
        assert secret not in combined


def test_apply_migrates_selectively_preserves_state_is_idempotent_and_loads_in_hermes(tmp_path):
    original_jobs = _prod_jobs()
    jobs_file = _make_store(tmp_path, copy.deepcopy(original_jobs), extra_top={"schema_extra": "keep-me"})

    first = _run_cli(str(jobs_file), "--apply")
    assert first.returncode == 0, first.stderr
    first_report = json.loads(first.stdout)
    assert first_report["mode"] == "apply"
    assert first_report["status"] == "updated"
    assert first_report["applied"] is True
    assert "CANARY_" not in (first.stdout + first.stderr)

    # No leftover temporary files, owner-only permissions preserved.
    assert [p.name for p in jobs_file.parent.iterdir() if p.suffix == ".tmp"] == []
    assert stat.S_IMODE(jobs_file.stat().st_mode) == 0o600

    migrated = json.loads(jobs_file.read_text(encoding="utf-8"))
    assert migrated["schema_extra"] == "keep-me"
    proactive, daily, other = migrated["jobs"]

    # Unrelated job untouched verbatim.
    assert other == original_jobs[2]

    # Non-prompt fields & runtime state untouched verbatim on both target jobs.
    for migrated_job, orig_job in ((proactive, original_jobs[0]), (daily, original_jobs[1])):
        assert {k: v for k, v in migrated_job.items() if k != "prompt"} == {
            k: v for k, v in orig_job.items() if k != "prompt"
        }

    # Custom prefix/suffix preserved, noisy clauses replaced with quiet contract.
    assert proactive["prompt"].startswith("检查我的核心课程 Canvas 公告与出分（CANARY_PROACTIVE_SECRET_123）。\n")
    assert proactive["prompt"].endswith(PROACTIVE_NEW_TAIL + "\n")
    assert PROACTIVE_OLD_TAIL not in proactive["prompt"]
    assert "[SILENT]" in proactive["prompt"]
    assert STANDALONE_NOTICE_SUFFIX in proactive["prompt"]

    assert daily["prompt"].startswith("扫描未来 72h 未交作业、0 分项、未发帖讨论与 3 天内考试（CANARY_DAILY_PREFIX_456）。")
    assert daily["prompt"].endswith("时间一律换算为 HKT（CANARY_DAILY_SUFFIX_457）。")
    assert DAILY_DDL_NEW_CLAUSE in daily["prompt"]
    assert DAILY_DDL_OLD_CLAUSES[0] not in daily["prompt"]

    # Real Hermes cron store loader reads the migrated jobs.json cleanly.
    with use_cron_store(jobs_file.parent.parent):
        loaded = load_jobs()
    assert [j["id"] for j in loaded] == ["job-proactive-1", "job-ddl-2", "job-other-3"]
    assert loaded[0]["prompt"] == proactive["prompt"]
    assert loaded[1]["prompt"] == daily["prompt"]

    # Second --apply is strictly idempotent and does not rewrite jobs.json.
    after_first_bytes = jobs_file.read_bytes()
    after_first_stat = jobs_file.stat()
    second = _run_cli(str(jobs_file), "--apply")
    assert second.returncode == 0, second.stderr
    second_report = json.loads(second.stdout)
    assert second_report["status"] == "unchanged"
    assert second_report["applied"] is False
    assert second_report["targets"][TARGET_PROACTIVE_CHECK]["action"] == "unchanged"
    assert second_report["targets"][TARGET_DAILY_DDL]["action"] == "unchanged"
    assert jobs_file.read_bytes() == after_first_bytes
    assert (jobs_file.stat().st_ino, jobs_file.stat().st_mtime_ns) == (
        after_first_stat.st_ino,
        after_first_stat.st_mtime_ns,
    )


def test_curly_quotes_and_bootstrap_default_prompt_sync(tmp_path):
    # Verify bootstrap_bots.py default Canvas prompt matches quiet contract and is idempotent.
    study_spec = next(spec for spec in bootstrap_bots.BOT_SPECS if spec["id"] == "study-assistant")
    bootstrap_routine = next(r for r in study_spec["routines"] if r["name"] == TARGET_PROACTIVE_CHECK)
    assert bootstrap_routine["prompt"] == BOOTSTRAP_PROACTIVE_PROMPT

    jobs_file = _make_store(
        tmp_path,
        [
            {"id": "j1", "name": TARGET_PROACTIVE_CHECK, "deliver": "bot-chat", "prompt": LEGACY_BOOTSTRAP_PROACTIVE_PROMPT},
            {"id": "j2", "name": TARGET_DAILY_DDL, "deliver": "bot-chat", "prompt": f"前置。{DAILY_DDL_OLD_CLAUSES[1]}后置。"},
        ],
    )
    report = migrate_jobs_file(jobs_file, apply=True)
    assert report.ok and report.applied is True
    saved = json.loads(jobs_file.read_text(encoding="utf-8"))["jobs"]
    assert saved[0]["prompt"] == BOOTSTRAP_PROACTIVE_PROMPT
    assert saved[1]["prompt"] == f"前置。{DAILY_DDL_NEW_CLAUSE}后置。"

    rerun = migrate_jobs_file(jobs_file, apply=True)
    assert rerun.ok and rerun.applied is False and rerun.status == "unchanged"


@pytest.mark.parametrize(
    ("raw_content", "expected_reason"),
    [
        ('{"broken": "CANARY_CORRUPT_SECRET"', "invalid_json"),
        ('[{"id": "1", "name": "canvas-proactive-check", "prompt": "CANARY_LIST"}]', "unknown_schema"),
        ('{"jobs": {"1": {"name": "canvas-proactive-check", "prompt": "CANARY_MAP"}}}', "unknown_schema"),
        ('{"jobs": ["CANARY_BAD_ITEM"]}', "unknown_schema"),
    ],
)
def test_rejects_unknown_schemas_without_modifying_or_leaking(tmp_path, raw_content, expected_reason):
    cron_dir = tmp_path / "bad" / "cron"
    cron_dir.mkdir(parents=True)
    jobs_file = cron_dir / "jobs.json"
    jobs_file.write_text(raw_content, encoding="utf-8")

    proc = _run_cli(str(jobs_file), "--apply")
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["status"] == "rejected"
    assert report["applied"] is False
    assert report["reason"] == expected_reason
    assert "CANARY_" not in (proc.stdout + proc.stderr)
    assert jobs_file.read_text(encoding="utf-8") == raw_content


def test_rejects_unrecognized_prompt_atomically_without_partial_write(tmp_path):
    jobs = _prod_jobs()
    # One valid target job + one unrecognized target job -> must refuse ALL writes.
    jobs[1]["prompt"] = "完全自定义未知格式提示：CANARY_UNKNOWN_PROMPT_999"
    jobs_file = _make_store(tmp_path, jobs)
    before = jobs_file.read_bytes()

    proc = _run_cli(str(jobs_file), "--apply")
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["status"] == "rejected"
    assert report["applied"] is False
    assert report["reason"] == "unrecognized_prompt_format"
    assert report["targets"][TARGET_PROACTIVE_CHECK]["action"] == "update"
    assert report["targets"][TARGET_DAILY_DDL]["action"] == "rejected"
    assert "CANARY_" not in (proc.stdout + proc.stderr)
    assert jobs_file.read_bytes() == before


def test_rejects_duplicate_target_no_agent_empty_prompt_and_symlinks(tmp_path):
    # Duplicate target name
    dup_file = _make_store(
        tmp_path / "dup",
        [
            {"id": "1", "name": TARGET_PROACTIVE_CHECK, "prompt": LEGACY_BOOTSTRAP_PROACTIVE_PROMPT},
            {"id": "2", "name": TARGET_PROACTIVE_CHECK, "prompt": LEGACY_BOOTSTRAP_PROACTIVE_PROMPT},
        ],
    )
    assert migrate_jobs_file(dup_file, apply=True).reason == "duplicate_target_job"

    # no_agent mode rejected
    script_file = _make_store(
        tmp_path / "no_agent",
        [{"id": "1", "name": TARGET_PROACTIVE_CHECK, "no_agent": True, "prompt": LEGACY_BOOTSTRAP_PROACTIVE_PROMPT}],
    )
    assert migrate_jobs_file(script_file, apply=True).reason == "unsupported_job_mode"

    # Empty prompt rejected
    empty_file = _make_store(
        tmp_path / "empty",
        [{"id": "1", "name": TARGET_DAILY_DDL, "prompt": "   "}],
    )
    assert migrate_jobs_file(empty_file, apply=True).reason == "invalid_prompt_field"

    # Symlink file refused without touching real target
    real_file = _make_store(tmp_path / "real", _prod_jobs())
    before = real_file.read_bytes()
    link_file = tmp_path / "linked_jobs.json"
    link_file.symlink_to(real_file)
    report = migrate_jobs_file(link_file, apply=True)
    assert report.status == "rejected" and report.reason == "symlink_refused"
    assert real_file.read_bytes() == before

    # Symlink parent directory refused
    link_dir = tmp_path / "linked_cron"
    link_dir.symlink_to(real_file.parent)
    dir_report = migrate_jobs_file(link_dir / "jobs.json", apply=True)
    assert dir_report.status == "rejected" and dir_report.reason == "symlink_refused"
    assert real_file.read_bytes() == before

    # Missing file rejected
    missing = migrate_jobs_file(tmp_path / "does-not-exist.json", apply=False)
    assert missing.status == "rejected" and missing.reason == "invalid_path"


def test_apply_fails_closed_when_jobs_lock_is_held_while_dry_run_still_reads(tmp_path):
    jobs_file = _make_store(tmp_path, _prod_jobs())
    before = jobs_file.read_bytes()
    lock_file = jobs_file.parent / ".jobs.lock"

    with open(lock_file, "a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            # Dry-run stays pure read-only and does not contend on .jobs.lock.
            dry = migrate_jobs_file(jobs_file, apply=False, lock_timeout=0.1)
            assert dry.ok and dry.status == "would_update"

            # Apply fails closed on lock timeout and leaves jobs.json intact.
            blocked = migrate_jobs_file(jobs_file, apply=True, lock_timeout=0.15)
            assert blocked.status == "rejected"
            assert blocked.applied is False
            assert blocked.reason == "lock_timeout"
            assert jobs_file.read_bytes() == before
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def test_missing_or_single_target_jobs_handled_cleanly(tmp_path):
    only_other = _make_store(tmp_path / "none", [{"id": "x", "name": "other-job", "prompt": "hi"}])
    before = only_other.read_bytes()
    res = migrate_jobs_file(only_other, apply=True)
    assert res.ok and res.status == "no_target_jobs" and res.applied is False
    assert only_other.read_bytes() == before

    single = _make_store(
        tmp_path / "single",
        [{"id": "1", "name": TARGET_PROACTIVE_CHECK, "prompt": LEGACY_BOOTSTRAP_PROACTIVE_PROMPT}],
    )
    res_single = migrate_jobs_file(single, apply=True)
    assert res_single.ok and res_single.status == "updated" and res_single.applied is True
    assert res_single.targets[TARGET_PROACTIVE_CHECK].action == "update"
    assert res_single.targets[TARGET_DAILY_DDL].action == "missing"


def test_silent_blocks_delivery_while_alerts_with_standalone_suffix_deliver(tmp_path):
    # Hermes cron scheduler suppresses bare [SILENT] before bot-chat delivery.
    assert _is_cron_silence_response("[SILENT]") is True
    assert _is_cron_silence_response("[SILENT]\n") is True

    # Real alerts (exam, imminent DDL, check failure) with our standalone notice are NEVER suppressed.
    exam_alert = f"CS101 期末考提醒：后天 09:00 (HKT)。\n{STANDALONE_NOTICE_SUFFIX}"
    ddl_alert = f"CS201 HW3 将于 18 小时后截止。\n{STANDALONE_NOTICE_SUFFIX}"
    error_alert = f"Canvas 巡检失败：API 返回 401（Token 可能已失效），未能核对最新动态。\n{STANDALONE_NOTICE_SUFFIX}"
    for alert in (exam_alert, ddl_alert, error_alert):
        assert _is_cron_silence_response(alert) is False

    # Personal hub inbox ignores [SILENT] receipts and ingests real Bot Chat cron replies.
    root = tmp_path / "hub"
    home = root / "profiles" / "study-assistant"
    home.mkdir(parents=True)
    (home / "profile.yaml").touch()
    box = home / "runtime" / inbox.DELIVERY_DIR_NAME
    box.mkdir(parents=True)
    now = int(time.time())

    (box / "silent-receipt.json").write_text(
        json.dumps({
            "delivery_id": "silent-receipt",
            "message": '[Cronjob "canvas-proactive-check" output — scheduled job]',
            "reply": "[SILENT]",
            "status": "settled",
        }),
        encoding="utf-8",
    )
    (box / "alert-receipt.json").write_text(
        json.dumps({
            "delivery_id": "alert-receipt",
            "message": '[Cronjob "canvas-daily-ddl" output — scheduled job]',
            "reply": ddl_alert,
            "status": "settled",
        }),
        encoding="utf-8",
    )
    inbox.scan(root, now)
    snap = inbox.snapshot(root)
    assert snap["unread"] == 1
    assert snap["items"][0]["priority"] == "high"
    assert "CS201 HW3" in snap["items"][0]["body"]
