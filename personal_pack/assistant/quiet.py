"""Offline selective idempotent migration to quiet Canvas cron jobs in an explicit jobs.json.

Only updates the ``prompt`` field of ``canvas-proactive-check`` and ``canvas-daily-ddl`` when they
match recognized patterns, preserving all other jobs, customizations, delivery targets and runtime
state. Rejects unknown schemas or unrecognized prompts without writing, and never prints job
contents to stdout or stderr.
"""

from __future__ import annotations

import argparse
import contextlib
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
from typing import Any, Callable, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

from utils.files import fsync_directory

TARGET_PROACTIVE_CHECK = "canvas-proactive-check"
TARGET_DAILY_DDL = "canvas-daily-ddl"
TARGET_JOB_NAMES: tuple[str, ...] = (TARGET_PROACTIVE_CHECK, TARGET_DAILY_DDL)

STANDALONE_NOTICE_SUFFIX = (
    "只报本次 Canvas 事项，不衔接主对话，不输出本条指令"
)

PROACTIVE_OLD_TAIL = "若仅为历史旧项翻页变动无实质新动态，简短说明即可。"
PROACTIVE_NEW_TAIL = (
    "若检查执行正常，且无实质新动态（含仅历史旧项翻页变动、无新公告/新出分/临近 72h 未交 DDL/3 天内考试变动），"
    "请仅回复 [SILENT]（严格只输出这 8 个 ASCII 字符，不要附加任何文字），以阻断进入主对话。"
    "若存在考试、临近截止、实质新增/变动，或检查失败/报错/登录失效/数据异常，必须照常清晰提醒，绝不回复 [SILENT] 或假报正常。"
    f"{STANDALONE_NOTICE_SUFFIX}，不要催用户做聊天里的上道题。"
)

DAILY_DDL_OLD_CLAUSES: tuple[str, ...] = (
    '若窗口内无未交 DDL、无 0 分与未发帖项、且 3 天内无考试，则只回一句"今日暂无 72h 内紧急 DDL"。',
    "若窗口内无未交 DDL、无 0 分与未发帖项、且 3 天内无考试，则只回一句“今日暂无 72h 内紧急 DDL”。",
)
DAILY_DDL_NEW_CLAUSE = (
    "若检查执行正常，且窗口内无未交 DDL、无 0 分与未发帖项、3 天内无考试且无实质新变动（仅历史旧项翻页变动视作无变动），"
    "请仅回复 [SILENT]（严格只输出这 8 个 ASCII 字符，不要附加任何文字），以阻断进入主对话；"
    '切勿输出"今日暂无 72h 内紧急 DDL"之类的空报。'
    "若存在临近未交 DDL、0 分/未发帖项、3 天内考试、实质变动，或检查失败/报错/登录失效/数据异常，必须照常清晰提醒，绝不回复 [SILENT] 或假报正常。"
    f"{STANDALONE_NOTICE_SUFFIX}，不要催用户做聊天里的上道题。"
)

LEGACY_BOOTSTRAP_PROACTIVE_PROMPT = (
    "请运行 `python3 ~/.hermes/personal_pack/scripts/canvas_check.py` 检查 Canvas 最新动态。"
    "如果返回 status=unconfigured，不要重复打扰（仅首次提醒一次如何配置 Token 或在 Screen 登录 Canvas）。"
    "如果 has_updates=false，请仅回复 [SILENT]（不要附加其他文字）。"
    "如果 has_updates=true，请用简洁清晰中文播报：新增课程公告（尤其改课/考试变动）、新出分（低分重点提示可帮复盘）、72小时内到期作业 DDL。"
)
BOOTSTRAP_PROACTIVE_PROMPT = (
    "请运行 `python3 ~/.hermes/personal_pack/scripts/canvas_check.py` 检查 Canvas 最新动态。"
    "如果返回 status=unconfigured，仅首次提醒一次如何配置 Token 或在 Screen 登录 Canvas，之后不要重复打扰。"
    "如果命令执行失败、返回 status=error、登录失效或数据异常，必须照常清晰提醒异常原因，绝不回复 [SILENT] 或假报正常。"
    "如果检查执行正常，且无实质新动态（has_updates=false，或仅为历史旧项翻页变动、无新增公告/新出分/临近 72h 未交 DDL/3 天内考试变动），请仅回复 [SILENT]（严格只输出这 8 个 ASCII 字符，不要附加任何文字），以阻断进入主对话。"
    f"如果有实质更新（新增课程公告尤其改课/考试变动、新出分尤其低分预警、72 小时内到期未交 DDL、3 天内考试）或异常/失败，请用简洁清晰中文播报。{STANDALONE_NOTICE_SUFFIX}，不要催用户做聊天里的上道题。"
)


@dataclass(frozen=True)
class TargetOutcome:
    """Leak-free per-target decision (never stores raw prompt or job content)."""

    action: str  # "update" | "unchanged" | "missing" | "rejected"
    rule: str
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"action": self.action, "rule": self.rule}
        if self.reason is not None:
            result["reason"] = self.reason
        return result


@dataclass(frozen=True)
class MigrationReport:
    """Leak-free migration report returned by ``migrate_jobs_file``."""

    mode: str  # "dry-run" | "apply"
    status: str  # "would_update" | "updated" | "unchanged" | "no_target_jobs" | "rejected"
    applied: bool
    jobs_file: str
    targets: dict[str, TargetOutcome]
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.status != "rejected"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "mode": self.mode,
            "status": self.status,
            "applied": self.applied,
            "jobs_file": self.jobs_file,
            "targets": {name: outcome.to_dict() for name, outcome in self.targets.items()},
        }
        if self.reason is not None:
            payload["reason"] = self.reason
        return payload


class _ValidationFailure(Exception):
    """Fail-closed validation or lock error carrying only a safe reason code."""

    def __init__(self, reason: str, targets: dict[str, TargetOutcome] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.targets = targets or {}


def _rewrite_proactive_check(prompt: str) -> tuple[str, str, str]:
    if prompt == BOOTSTRAP_PROACTIVE_PROMPT:
        return ("unchanged", prompt, "bootstrap_quiet")
    if prompt == LEGACY_BOOTSTRAP_PROACTIVE_PROMPT:
        return ("update", BOOTSTRAP_PROACTIVE_PROMPT, "bootstrap_upgrade")

    body = prompt.rstrip()
    trailing = prompt[len(body):]
    if body.endswith(PROACTIVE_NEW_TAIL) and PROACTIVE_OLD_TAIL not in body:
        return ("unchanged", prompt, "proactive_prod_quiet")
    if (
        body.endswith(PROACTIVE_OLD_TAIL)
        and body.count(PROACTIVE_OLD_TAIL) == 1
        and PROACTIVE_NEW_TAIL not in body
    ):
        return ("update", body[: -len(PROACTIVE_OLD_TAIL)] + PROACTIVE_NEW_TAIL + trailing, "proactive_prod_tail")
    return ("rejected", prompt, "unrecognized_prompt_format")


def _rewrite_daily_ddl(prompt: str) -> tuple[str, str, str]:
    has_new = DAILY_DDL_NEW_CLAUSE in prompt
    matched_old = [clause for clause in DAILY_DDL_OLD_CLAUSES if clause in prompt]
    if has_new and not matched_old and prompt.count(DAILY_DDL_NEW_CLAUSE) == 1:
        return ("unchanged", prompt, "daily_ddl_quiet")
    if not has_new and len(matched_old) == 1:
        old_clause = matched_old[0]
        if prompt.count(old_clause) == 1:
            return ("update", prompt.replace(old_clause, DAILY_DDL_NEW_CLAUSE, 1), "daily_ddl_prod_clause")
    return ("rejected", prompt, "unrecognized_prompt_format")


_REWRITERS: dict[str, Callable[[str], tuple[str, str, str]]] = {
    TARGET_PROACTIVE_CHECK: _rewrite_proactive_check,
    TARGET_DAILY_DDL: _rewrite_daily_ddl,
}


def _validate_regular_path(jobs_path: Path) -> Path:
    if not str(jobs_path).strip():
        raise _ValidationFailure("invalid_path")
    expanded = jobs_path.expanduser()
    if expanded.is_symlink() or expanded.parent.is_symlink():
        raise _ValidationFailure("symlink_refused")
    if not expanded.exists() or not expanded.is_file():
        raise _ValidationFailure("invalid_path")
    return expanded


def _load_and_validate_store(jobs_path: Path) -> dict[str, Any]:
    try:
        raw = jobs_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _ValidationFailure("invalid_encoding") from exc
    except OSError as exc:
        raise _ValidationFailure("io_error") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise _ValidationFailure("invalid_json") from exc

    if not isinstance(data, dict):
        raise _ValidationFailure("unknown_schema")
    jobs = data.get("jobs")
    if not isinstance(jobs, list) or any(not isinstance(item, dict) for item in jobs):
        raise _ValidationFailure("unknown_schema")
    return data


def _plan_store(data: dict[str, Any]) -> tuple[dict[str, TargetOutcome], dict[int, str]]:
    jobs: list[dict[str, Any]] = data["jobs"]
    matches: dict[str, list[int]] = {name: [] for name in TARGET_JOB_NAMES}
    for idx, job in enumerate(jobs):
        name = job.get("name")
        if isinstance(name, str) and name in matches:
            matches[name].append(idx)

    outcomes: dict[str, TargetOutcome] = {}
    prompt_updates: dict[int, str] = {}
    first_rejection: str | None = None

    for name in TARGET_JOB_NAMES:
        indices = matches[name]
        if not indices:
            outcomes[name] = TargetOutcome(action="missing", rule="not_present")
            continue
        if len(indices) > 1:
            outcomes[name] = TargetOutcome(action="rejected", rule="validation", reason="duplicate_target_job")
            first_rejection = first_rejection or "duplicate_target_job"
            continue

        idx = indices[0]
        job = jobs[idx]
        if job.get("no_agent") is True:
            outcomes[name] = TargetOutcome(action="rejected", rule="validation", reason="unsupported_job_mode")
            first_rejection = first_rejection or "unsupported_job_mode"
            continue

        prompt = job.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            outcomes[name] = TargetOutcome(action="rejected", rule="validation", reason="invalid_prompt_field")
            first_rejection = first_rejection or "invalid_prompt_field"
            continue

        action, new_prompt, rule = _REWRITERS[name](prompt)
        if action == "rejected":
            outcomes[name] = TargetOutcome(action="rejected", rule="validation", reason=rule)
            first_rejection = first_rejection or rule
        elif action == "update":
            outcomes[name] = TargetOutcome(action="update", rule=rule)
            prompt_updates[idx] = new_prompt
        else:
            outcomes[name] = TargetOutcome(action="unchanged", rule=rule)

    if first_rejection is not None:
        raise _ValidationFailure(first_rejection, outcomes)
    return outcomes, prompt_updates


@contextlib.contextmanager
def _acquire_jobs_lock(jobs_path: Path, timeout: float) -> Iterator[None]:
    """Acquire exclusive advisory lock on ``<dir>/.jobs.lock`` matching ``cron/jobs.py``; fail closed."""
    lock_path = jobs_path.parent / ".jobs.lock"
    if lock_path.is_symlink():
        raise _ValidationFailure("symlink_refused")

    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    try:
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise _ValidationFailure("lock_error") from exc

    locked = False
    try:
        if fcntl is not None:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise _ValidationFailure("lock_timeout")
                    time.sleep(0.05)
                except OSError as exc:
                    raise _ValidationFailure("lock_error") from exc
        yield
    finally:
        if locked and fcntl is not None:
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(fd)


def _atomic_write_json(jobs_path: Path, data: dict[str, Any], before_stat: os.stat_result) -> None:
    """Stage, fsync, preserve mode/owner, atomically replace, and fsync parent dir."""
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(
            dir=jobs_path.parent, prefix=".jobs_quiet_", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())

        # Preserve owner/group bits without introducing world permissions.
        mode = (stat.S_IMODE(before_stat.st_mode) & 0o660) or 0o600
        with contextlib.suppress(OSError):
            os.chmod(tmp_path, mode)
        if os.name == "posix" and os.geteuid() == 0:
            with contextlib.suppress(OSError):
                os.chown(tmp_path, before_stat.st_uid, before_stat.st_gid)

        os.replace(tmp_path, jobs_path)
        tmp_path = None
        fsync_directory(jobs_path.parent)
    except OSError as exc:
        raise _ValidationFailure("io_error") from exc
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)


def _status_for_plan(outcomes: dict[str, TargetOutcome], *, applied: bool) -> str:
    if any(o.action == "update" for o in outcomes.values()):
        return "updated" if applied else "would_update"
    if all(o.action == "missing" for o in outcomes.values()):
        return "no_target_jobs"
    return "unchanged"


def migrate_jobs_file(
    jobs_file: Path | str,
    *,
    apply: bool = False,
    lock_timeout: float = 10.0,
) -> MigrationReport:
    """Inspect or selectively migrate the two Canvas cron job prompts in an explicit ``jobs.json``.

    Default ``apply=False`` is strictly read-only (does not create locks or temp files).
    With ``apply=True``, acquires ``<dir>/.jobs.lock`` (same lock as ``cron/jobs.py``), re-reads
    and re-validates under the lock, updates only matched target prompts, and replaces atomically.
    """
    mode = "apply" if apply else "dry-run"
    raw_label = str(jobs_file)
    if lock_timeout <= 0:
        return MigrationReport(
            mode=mode, status="rejected", applied=False, jobs_file=raw_label,
            targets={}, reason="invalid_lock_timeout",
        )

    try:
        path = _validate_regular_path(Path(jobs_file))
        if not apply:
            data = _load_and_validate_store(path)
            outcomes, _ = _plan_store(data)
            return MigrationReport(
                mode=mode,
                status=_status_for_plan(outcomes, applied=False),
                applied=False,
                jobs_file=str(path),
                targets=outcomes,
            )

        with _acquire_jobs_lock(path, lock_timeout):
            path = _validate_regular_path(path)
            try:
                before_stat = os.stat(path)
            except OSError as exc:
                raise _ValidationFailure("io_error") from exc
            data = _load_and_validate_store(path)
            outcomes, prompt_updates = _plan_store(data)
            if not prompt_updates:
                return MigrationReport(
                    mode=mode,
                    status=_status_for_plan(outcomes, applied=False),
                    applied=False,
                    jobs_file=str(path),
                    targets=outcomes,
                )
            for idx, new_prompt in prompt_updates.items():
                data["jobs"][idx]["prompt"] = new_prompt
            _atomic_write_json(path, data, before_stat)
            return MigrationReport(
                mode=mode,
                status="updated",
                applied=True,
                jobs_file=str(path),
                targets=outcomes,
            )
    except _ValidationFailure as failure:
        return MigrationReport(
            mode=mode,
            status="rejected",
            applied=False,
            jobs_file=raw_label,
            targets=failure.targets,
            reason=failure.reason,
        )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m personal_pack.assistant.quiet",
        description="Offline selective idempotent migration to quiet Canvas cron prompts (dry-run by default).",
    )
    parser.add_argument(
        "jobs_file",
        type=Path,
        help="Explicit path to a profile's cron/jobs.json file.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply validated prompt updates atomically under .jobs.lock (default is read-only dry-run).",
    )
    parser.add_argument(
        "--lock-timeout",
        type=float,
        default=10.0,
        help="Seconds to wait for .jobs.lock during --apply before failing closed (default: 10).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = migrate_jobs_file(
        args.jobs_file,
        apply=args.apply,
        lock_timeout=args.lock_timeout,
    )
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
