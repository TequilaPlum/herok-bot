"""PA cron-to-inbox routing for allowlisted same-profile Bot Chat notifications.

Routes verified ordinary notifications from allowlisted routines directly into
``personal_pack/hub/inbox.py`` (and its push outbox) instead of waking Bot Chat
with a synthetic user turn. Urgent exam/DDL/grade/anomaly/unclear-risk payloads,
failures, attachments, non-allowlisted jobs (including ``morning-ai-podcast``),
cross-profile deliveries, missing inbox setups, and any runtime/storage error
always fall back to the original reliable Bot Chat delivery lane.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import time
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from . import inbox

logger = logging.getLogger("cron.scheduler")

ALLOWLISTED_JOBS: frozenset[str] = frozenset({
    "canvas-proactive-check",
    "canvas-daily-ddl",
    "weekly-fitness-review",
})

_CANVAS_JOBS: frozenset[str] = frozenset({
    "canvas-proactive-check",
    "canvas-daily-ddl",
})

_REQUIRED_INBOX_TABLES: frozenset[str] = frozenset({
    "seen",
    "items",
    "devices",
    "outbox",
})

_MAX_INBOX_BODY_CHARS = 12_000
_MAX_NO_CHANGE_CHARS = 220
_MAX_NO_CHANGE_LINES = 4
_MIN_CLASSIFIABLE_CHARS = 8

RouteKind = Literal["inbox", "silent", "bot_chat"]


@dataclass(frozen=True)
class RouteDecision:
    route: RouteKind
    reason: str
    job_name: str
    body: str = ""


_ATTACHMENT_RE = re.compile(r"(?m)^\s*MEDIA:|\[\[as_document\]\]", re.IGNORECASE)
_SILENT_SENTINELS = frozenset({"[SILENT]", "SILENT", "NO_REPLY", "[NO_REPLY]", "NO REPLY"})
_REDACTION_FAILED_MARKER = "[REDACTED - redaction failed]"

_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_NUMERIC_RATIO_RE = re.compile(r"(?<!\d)\d{1,3}(?:\.\d+)?\s*/\s*\d{1,3}(?:\.\d+)?(?!\d)")
_PERCENT_RE = re.compile(r"\d+(?:\.\d+)?%")
_WORD_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]{2,}")

# Any contrast, error, auth, uncertainty, or positive finding disqualifies silent suppression.
_NO_CHANGE_BLOCKER_RE = re.compile(
    r"但|不过|然而|但是|除了|另有|此外有|注意|提醒|紧急|立即|立刻|尽快|建议|需要|请检查|请确认|请处理|请登录|请重新|"
    r"报错|错误|失败|超时|崩溃|中断|无法|不可用|未配置|失效|过期|断连|限流|权限|警告|告警|预警|受伤|疼痛|风险|隐患|"
    r"不确定|疑似|未知|新增了|有新|已出分|已发布|已更新|已公布|改课|调课|停课|补考|逾期|超期|缺交|漏交|未提交|不及格|"
    r"低分|扣分|今天截止|今晚截止|今日截止|明天截止|即将截止|"
    r"\b(?:but|however|except|urgent|warning|error|exception|fail(?:ed|ure)?|timeout|unconfigured|expired|"
    r"unauthorized|forbidden|risk|uncertain|unable|cannot|traceback|overdue|missing|new\s+announcement|"
    r"new\s+grade|score|due\s+(?:today|tonight|tomorrow|soon))\b",
    re.IGNORECASE,
)

_NO_CHANGE_INTRO_RE = re.compile(
    r"^(?:(?:今日|今天|本次|本周|每日|例行)?\s*(?:Canvas|学业|DDL|运动|健身|周度)?\s*"
    r"(?:主动)?(?:巡检|检查|复盘|提醒|动态|结果|状态|汇总)(?:完成|完毕|结果)?)$",
    re.IGNORECASE,
)

_NO_CHANGE_CLAUSE_RE = re.compile(
    r"^(?:"
    r"(?:(?:今日|今天|本周|目前|当前|近期|本次|未来\s*\d+\s*(?:小时|天|日)(?:内)?|"
    r"Canvas|系统|所有课程|全部课程|课程|作业|公告|成绩|分数|训练|考试|DDL)\s*)*"
    r"(?:均|都)?(?:暂)?(?:无|没有|未发现|未检测到|未见|无需|不用|不必|不需要|不打扰)[^\s].*|"
    r"一切正常|保持正常|无变化|暂无变化|没有变化|无新变化|无实质变化|无新增|暂无新增|"
    r"无更新|暂无更新|无新动态|暂无新动态|无待办|暂无待办|无异常|暂无异常|静默|无需打扰|无需提醒|"
    r"has_updates\s*=\s*false|"
    r"no\s+(?:new\s+)?(?:updates?|changes?|announcements?|deadlines?|ddls?|grades?|scores?|alerts?|issues?|items?|activity|data)|"
    r"nothing\s+(?:new|to\s+report|changed)|all\s+clear"
    r")$",
    re.IGNORECASE,
)

# Narrowly strips explicit negated-absence statements before escalation keyword checks so
# ordinary reports like "无新出分、无临近 DDL；CS101 新增 Week 8 课件" do not falsely escalate.
_BENIGN_NEGATION_RE = re.compile(
    r"(?:(?:均|都)?(?:暂)?(?:无|没有|未发现|未检测到|未见)\s*(?:新增|新|临近|近期|紧急|任何)?\s*(?:的)?\s*(?:课程)?\s*"
    r"(?:公告|出分|成绩(?:变化|变动|更新)?|考试(?:变动|安排|通知)?|改课|调课|停课|DDL|截止(?:作业|任务)?|"
    r"异常|报错|错误|失败|风险|警告|提醒))|"
    r"(?:(?:新)?(?:出分|成绩(?:变化|变动)?|考试(?:变动|安排)?|临近\s*DDL|紧急\s*DDL|异常)\s*[:：]\s*(?:暂无|无|没有|none))|"
    r"\bno\s+(?:new\s+)?(?:exams?|deadlines?|ddls?|grades?|scores?|errors?|warnings?|issues?|anomalies|risks?)\b",
    re.IGNORECASE,
)

_ANOMALY_RE = re.compile(
    r"异常|报错|错误|失败|超时|崩溃|中断|不可用|无法访问|无法获取|无法登录|无法读取|无法拉取|登录失效|"
    r"cookie\s*过期|token\s*过期|凭据过期|认证失败|授权失效|未配置|拉取失败|抓取失败|解析失败|脚本失败|"
    r"断连|限流|警告|告警|预警|受伤|疼痛|拉伤|胸闷|头晕|发烧|过度训练|心率异常|"
    r"\b(?:error|exception|traceback|failed|failure|timeout|timed\s*out|crash(?:ed)?|unconfigured|"
    r"expired|unauthorized|forbidden|http\s*[45]\d\d|rate\s*limit|warning|alert|anomaly|injury|pain)\b",
    re.IGNORECASE,
)

_UNCLEAR_RISK_RE = re.compile(
    r"不确定|无法确认|无法判断|难以判断|疑似|可能漏报|可能遗漏|可能有变动|风险|隐患|待核实|待确认|"
    r"请手动|请人工|需人工|需要确认|需确认|需审批|需要审批|信息不全|数据缺失|状态未知|未知状态|时间不明|日期不明|"
    r"\b(?:uncertain|ambiguous|unknown\s+status|unverified|suspicious|risk|manual\s+check|"
    r"needs?\s+(?:confirmation|review|attention|action)|incomplete\s+data|partial\s+result)\b",
    re.IGNORECASE,
)

_URGENT_EXAM_RE = re.compile(
    r"考试|期中|期末|补考|缓考|重修|考场|准考证|监考|开卷|闭卷|答辩|改课|调课|停课|补课|改期|"
    r"临时变动|时间变更|地点变更|"
    r"\b(?:exam|midterm|final\s+(?:exam|test|paper)|makeup\s+exam|reschedul\w*|class\s+cancel\w*)\b",
    re.IGNORECASE,
)

_URGENT_DDL_RE = re.compile(
    r"紧急|今日截止|今天截止|今晚截止|当天截止|明天截止|明日截止|即将截止|马上截止|临近截止|最后期限|"
    r"(?:今日|今天|今晚|当天|明天|明日)[^\n。；;]{0,16}(?:截止|提交|到期|DDL)|"
    r"(?:截止|到期|DDL)[^\n。；;]{0,12}(?:今日|今天|今晚|明天|明日)|"
    r"逾期|超期|已过期|缺交|漏交|未提交|未交|补交|倒计时|"
    r"(?:仅剩|不足)\s*\d+\s*(?:小时|分钟|天)|"
    r"(?:还剩|剩余)\s*(?:\d+\s*(?:小时|分钟|h|hr|hrs)|[12]\s*天)|"
    r"\d+\s*(?:小时|分钟|h|hr|hrs)\s*内|24\s*小时|48\s*小时|"
    r"今晚\s*\d|今天\s*\d{1,2}[:：]\d{2}|明天\s*\d{1,2}[:：]\d{2}|"
    r"临近\s*DDL|DDL\s*临近|紧急\s*DDL|DDL\s*预警|尽快提交|立即提交|立刻提交|"
    r"\b(?:urgent|asap|overdue|missing\s+submission|"
    r"due\s+(?:today|tonight|tomorrow|soon|within\s+\d+\s*(?:hours?|hrs?|h|minutes?|mins?))|"
    r"deadline\s+(?:today|tonight|tomorrow|approaching))\b",
    re.IGNORECASE,
)

_GRADE_CHANGE_RE = re.compile(
    r"出分|成绩|得分|分数变动|分数更新|评分|批改|挂科|不及格|低分|扣分|均分|排名|GPA|绩点|"
    r"\b(?:grade|grades|graded|grading|score|scored|gpa|rubric|low\s+score|failed\s+(?:quiz|exam|assignment|course))\b",
    re.IGNORECASE,
)


def _job_name(job: Mapping[str, Any]) -> str:
    return str(job.get("name") or job.get("id") or "").strip()


def _scrub(text: str) -> str | None:
    """Fail-closed egress redaction matching cron/scheduler_delivery._redact_cron_payload."""
    if not text:
        return ""
    try:
        from agent.redact import redact_sensitive_text

        return redact_sensitive_text(text, force=True)
    except Exception as exc:  # health: allow BLE001 -- fail closed to Bot Chat if redactor breaks
        logger.warning("Personal inbox routing redaction failed: %s", exc)
        return None


def _is_explicit_no_change_short_report(text: str) -> bool:
    if len(text) > _MAX_NO_CHANGE_CHARS or len(text.splitlines()) > _MAX_NO_CHANGE_LINES:
        return False
    if (
        _URL_RE.search(text)
        or "|" in text
        or "](" in text
        or _NUMERIC_RATIO_RE.search(text)
        or _PERCENT_RE.search(text)
    ):
        return False
    if _NO_CHANGE_BLOCKER_RE.search(text):
        return False
    # Split optional leading check header ("Canvas 巡检完成：...") then verify every clause.
    parts = [part.strip() for part in re.split(r"[：:]", text, maxsplit=1)]
    if len(parts) == 2 and _NO_CHANGE_INTRO_RE.fullmatch(parts[0]):
        clauses_text = parts[1]
    else:
        clauses_text = text
    clauses = [c.strip(" \t\r\n·-•*（）()") for c in re.split(r"[，,、；;。\n!！]+", clauses_text)]
    clauses = [c for c in clauses if c]
    if not clauses:
        return False
    saw_negated = False
    for idx, clause in enumerate(clauses):
        if _NO_CHANGE_CLAUSE_RE.fullmatch(clause):
            saw_negated = True
            continue
        if idx == 0 and _NO_CHANGE_INTRO_RE.fullmatch(clause):
            continue
        return False
    return saw_negated


def classify_notification(
    job: Mapping[str, Any],
    content: str,
    *,
    for_failure: bool = False,
) -> RouteDecision:
    """Classify one cron output into ``inbox``, ``silent``, or conservative ``bot_chat`` fallback."""
    name = _job_name(job)
    if for_failure:
        return RouteDecision("bot_chat", "for_failure", name)
    if name not in ALLOWLISTED_JOBS:
        return RouteDecision("bot_chat", "not_allowlisted", name)
    if not isinstance(content, str):
        return RouteDecision("bot_chat", "non_string_content", name)
    text = content.strip()
    if not text:
        return RouteDecision("bot_chat", "empty_content", name)
    if _REDACTION_FAILED_MARKER in text:
        return RouteDecision("bot_chat", "redaction_failed", name)
    if _ATTACHMENT_RE.search(text):
        return RouteDecision("bot_chat", "has_attachment", name)
    if text.upper() in _SILENT_SENTINELS:
        return RouteDecision("silent", "explicit_silence_marker", name)
    if _is_explicit_no_change_short_report(text):
        return RouteDecision("silent", "explicit_no_change", name)
    if len(text) > _MAX_INBOX_BODY_CHARS:
        return RouteDecision("bot_chat", "oversized_content", name)
    if (text.startswith("{") and text.endswith("}")) or (text.startswith("[") and text.endswith("]")):
        return RouteDecision("bot_chat", "structured_raw_payload", name)
    if len(text) < _MIN_CLASSIFIABLE_CHARS or not _WORD_CHAR_RE.search(text):
        return RouteDecision("bot_chat", "ambiguous_short_payload", name)

    scan_text = _BENIGN_NEGATION_RE.sub(" ", text)
    if _ANOMALY_RE.search(scan_text):
        return RouteDecision("bot_chat", "anomaly", name)
    if _UNCLEAR_RISK_RE.search(scan_text):
        return RouteDecision("bot_chat", "unclear_risk", name)
    if _URGENT_EXAM_RE.search(scan_text):
        return RouteDecision("bot_chat", "urgent_exam", name)
    if _URGENT_DDL_RE.search(scan_text):
        return RouteDecision("bot_chat", "urgent_ddl", name)
    if _GRADE_CHANGE_RE.search(scan_text) or (name in _CANVAS_JOBS and _NUMERIC_RATIO_RE.search(scan_text)):
        return RouteDecision("bot_chat", "grade_change", name)
    return RouteDecision("inbox", "ordinary_notification", name, body=text)


def _resolve_personal_context(source_home: Path, target_home: Path) -> tuple[Path, str] | None:
    """Resolve ``(root, profile_name)`` only for a same-profile PA deployment with a live inbox."""
    if not source_home.is_absolute() or not target_home.is_absolute():
        return None
    if source_home.is_symlink() or target_home.is_symlink() or source_home != target_home:
        return None
    if target_home.parent.name == "profiles":
        root = target_home.parent.parent
        profile_name = target_home.name
    else:
        root = target_home
        profile_name = "default"
    if target_home.parent.is_symlink() or root.is_symlink():
        return None
    known_profiles = inbox.profiles(root)
    registered_home = known_profiles.get(profile_name)
    if registered_home is None or registered_home.resolve() != target_home:
        return None
    data_dir = root / "personal-data"
    marker = data_dir / "assistant-v1"
    enabled = data_dir / "enabled"
    db_path = data_dir / "center.sqlite3"
    if not data_dir.is_dir() or data_dir.is_symlink():
        return None
    if any(not path.is_file() or path.is_symlink() for path in (marker, enabled, db_path)):
        return None
    return root, profile_name


def _has_initialized_inbox(root: Path) -> bool:
    """Verify ``center.sqlite3`` is an existing initialized inbox DB without creating one."""
    db_path = root / "personal-data" / "center.sqlite3"
    if not db_path.is_file() or db_path.is_symlink():
        return False
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            version = db.execute("PRAGMA user_version").fetchone()
            if not version or int(version[0]) < 1:
                return False
            tables = {
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            return _REQUIRED_INBOX_TABLES.issubset(tables)
    except (sqlite3.Error, OSError, ValueError):
        return False


def _has_parked_bot_chat_record(source_home: Path, delivery_id: str) -> bool:
    pending_file = source_home / "cron" / "bot_chat_pending" / f"{delivery_id}.json"
    return pending_file.exists() or pending_file.is_symlink()


def maybe_route_bot_chat(
    job: dict[str, Any],
    content: str,
    source_home: Path,
    target_home: Path,
    delivery_id: str,
    target: str,
    *,
    for_failure: bool = False,
    now: int | None = None,
) -> bool:
    """Attempt PA inbox routing for a same-profile allowlisted Bot Chat delivery.

    Returns ``True`` only when the delivery reached a real durable disposition (written
    and verified in ``center.sqlite3`` with push outbox enqueued, or explicitly suppressed
    as a no-change short report). Returns ``False`` for every escalation, ineligible job,
    or failure so ``_deliver_to_bot_chat`` falls back to the original Bot Chat chain.
    """
    try:
        if for_failure or _job_name(job) not in ALLOWLISTED_JOBS:
            return False
        if _has_parked_bot_chat_record(source_home, delivery_id):
            return False
        context = _resolve_personal_context(source_home, target_home)
        if context is None:
            return False
        root, profile_name = context
        scrubbed_body = _scrub(content)
        if scrubbed_body is None:
            return False
        raw_name = _job_name(job)
        scrubbed_name = _scrub(raw_name)
        if scrubbed_name is None or scrubbed_name != raw_name:
            return False
        decision = classify_notification(job, scrubbed_body, for_failure=for_failure)
        if decision.route == "bot_chat":
            return False
        if not _has_initialized_inbox(root):
            return False
        if decision.route == "silent":
            job.setdefault("_bot_chat_delivery_receipts", {})[target] = {
                "status": "suppressed",
                "delivery_id": delivery_id,
            }
            job["_notification_all_targets_suppressed"] = True
            logger.info(
                "Job '%s': suppressed no-change notification for profile '%s' (receipt=%s, reason=%s)",
                job.get("id", "?"),
                profile_name,
                delivery_id,
                decision.reason,
            )
            return True
        stamp = int(time.time()) if now is None else int(now)
        with inbox.database(root) as db:
            inbox.add(db, profile_name, delivery_id, decision.job_name, decision.body, stamp)
            recorded = db.execute(
                "SELECT 1 FROM seen WHERE profile=? AND receipt=?",
                (profile_name, delivery_id),
            ).fetchone()
            if not recorded:
                raise RuntimeError("inbox receipt verification failed")
        job.setdefault("_bot_chat_delivery_receipts", {})[target] = {
            "status": "inbox",
            "delivery_id": delivery_id,
        }
        logger.info(
            "Job '%s': routed notification to personal inbox for profile '%s' (receipt=%s, reason=%s)",
            job.get("id", "?"),
            profile_name,
            delivery_id,
            decision.reason,
        )
        return True
    except Exception as exc:  # health: allow BLE001 -- any routing/inbox error falls back to Bot Chat
        logger.warning(
            "Job '%s': personal inbox routing fell back to Bot Chat (receipt=%s): %s",
            job.get("id", "?"),
            delivery_id,
            exc,
        )
        return False
