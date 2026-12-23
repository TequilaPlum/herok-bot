"""Generic profile+session working memory for personal assistant chats.

Tracks active task focus, uncompleted next steps, teaching progress
(taught / attempted / mastered), and user corrections across restarts,
context compression, and off-topic interruptions without altering historical
messages or the cached system prompt.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import time
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 72 * 3600
MAX_TAUGHT = 3
MAX_ATTEMPTED = 3
MAX_MASTERED = 4
MAX_PENDING = 3
MAX_CORRECTIONS = 3
MAX_ITEM_CHARS = 80
MAX_TOPIC_CHARS = 80
MAX_NEXT_STEP_CHARS = 100
MAX_NOTE_CHARS = 480
MAX_TAIL_DIGESTS = 16
MAX_SESSIONS_PER_PROFILE = 64
MAX_EVENT_ROWS = 256

_AUTOMATED_PREFIXES = (
    '[cronjob ',
    'cronjob response:',
    '[scheduled job',
    '[system:',
    '[system note:',
    '[context',
    '[prior context',
    '[important: background',
    '[your active task list',
    '[planning state preserved',
    '[async delegation',
    '[out-of-band',
    '[automation',
    '[notification',
    '[工作记忆',
    '## context recovery',
    '## user messages (verbatim',
    'context compaction',
    'conversation summary',
)
_SILENT_MARKERS = frozenset({'[SILENT]', 'SILENT', 'NO_REPLY', 'NO REPLY', '[静默]', '静默', '[沉默]', '沉默'})
_SKIP_DISPLAY_KINDS = frozenset({
    'hidden', 'diagnostic', 'internal_notification', 'process_complete', 'async_delegation_complete',
})

_MEMORY_BLOCK_RE = re.compile(r'<\s*memory-context\s*>[\s\S]*?</\s*memory-context\s*>', re.IGNORECASE)
_TOOL_CALL_BLOCK_RE = re.compile(r'<\s*tool_call\s*>[\s\S]*?</\s*tool_call\s*>', re.IGNORECASE)
_SYSTEM_NOTE_RE = re.compile(r'\[System note:[^\]]*\]', re.IGNORECASE)
_FOCUS_BLOCK_RE = re.compile(r'\[工作记忆（[^\]]*\][\s\S]*?(?=\n\n|$)')
_MEDIA_LINE_RE = re.compile(r'(?m)^MEDIA:\S+.*$')
_GATEWAY_TS_RE = re.compile(r'^\[\d{4}-\d{2}-\d{2}[T ][^\]]{1,32}\]\s*')
_MARKDOWN_DECOR_RE = re.compile(r'[*_`]+')

_PRIVATE_KEY_RE = re.compile(
    r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)'
)
_AUTH_HEADER_RE = re.compile(r'(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}')
_VENDOR_TOKEN_RE = re.compile(
    r'\b(?:sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_-]{16,}|'
    r'xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b'
)
_JWT_RE = re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b')
_KV_SECRET_RE = re.compile(
    r'(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?token|refresh[_-]?token|'
    r'client[_-]?secret|cookie|authorization|session[_-]?secret)\s*([:=])\s*["\']?([^\s"\'，。；;]{4,})["\']?'
)
_ZH_SECRET_RE = re.compile(
    r'(密码|口令|密钥|私钥|验证码|动态码|校验码|授权码|令牌)\s*([:：是为]?)\s*([A-Za-z0-9._~+/=-]{4,})'
)
_QUERY_SECRET_RE = re.compile(
    r'(?i)([?&](?:access_token|token|api_key|apikey|secret|password|sig|signature|x-amz-signature)=)[^&\s]+'
)

_CLEAR_TASK_RE = re.compile(
    r'(?:(?:明确)?(?:结束|完成|终止|停止|取消|忘掉|忘记|清除|清空|重置|放下)(?:掉)?'
    r'(?:刚才|刚刚|当前|目前|这个|这一|本次|上面)?(?:的)?(?:任务|焦点|话题|进度|这题|这道题|练习|教学|训练))'
    r'|(?:^(?:今天|先|就)?(?:到这里|到此为止|不学了|不练了|不用继续了|不用再管了)[。！!]*$)'
    r'|(?:^(?:clear|forget|reset|finish|end|stop)\s+(?:the\s+)?(?:current\s+)?(?:task|focus|topic)\b)',
    re.IGNORECASE,
)
_RESUME_RE = re.compile(
    r'^(?:(?:我们)?(?:继续|接着)(?:刚才|刚刚|前面|上次|上面|刚才那题|那题|讲|学|练|做|吧|来)?[。！!？?]*$'
    r'|(?:回到|继续)(?:刚才|刚刚|前面|上次|主任务|那题|那个任务)[。！!？?]*$'
    r'|(?:刚才|刚刚)(?:说到|讲到|做到|练到|进行到)(?:哪|哪里|哪儿)了[？?]*$'
    r'|(?:下一步|下面呢|下一题|下一组|继续吧|接着来)[。！!？?]*$'
    r'|(?:continue|resume|go on|keep going|where were we|next step)[.!?]*)$',
    re.IGNORECASE,
)
_PHATIC_RE = re.compile(
    r'^(?:你好|您好|早上好|早安|午安|晚上好|晚安|谢谢|多谢|感谢|好的|好吧|收到|明白|嗯+|哦+|ok|okay|thanks|thank you|hi|hello)[。！!~～]*$',
    re.IGNORECASE,
)
_CORRECTION_RE = re.compile(
    r'(?:不对|错了|弄错了|搞反了|搞错了|理解错了|不是这样|不是这个意思|跳步|没算完|太抽象|没搞明白|还是不懂|为啥还有|别跳过|先别跳|'
    r'没太搞明白|没弄懂|不会算|不会啊|黑话|零基础|太快了|讲太快|慢一点|慢点|一步一步|重讲|重新讲|重新来|不要直接给答案|别直接给答案|以.{1,20}为准|我问的是|我说的是)'
    r'|(?:\b(?:wrong|not that|don\'?t skip|too fast|step by step|start over)\b)',
    re.IGNORECASE,
)
_NEW_MAIN_TASK_RE = re.compile(
    r'^(?:(?:现在|接下来)?(?:开始|改|换个?新?的?(?:任务|主题|话题|题目)|正式开始))'
    r'|(?:^(?:教我|讲题|从头讲|复习|开始训练|帮我写|帮我做|帮我实现|帮我分析))',
    re.IGNORECASE,
)
_ASIDE_PREFIX_RE = re.compile(r'^(?:顺便|插一句|另外|先帮我|先查|顺手)')
_LOOKUP_VERB_RE = re.compile(r'(?:查(?:一下|下|看|找)?|看(?:一下|下|看)?|找(?:一下|下)?|翻(?:一下|下)?|搜(?:一下|下)?|有没有|在[哪儿里])')
_UTILITY_NOUN_RE = re.compile(
    r'(?:考场|座位号?|准考证|截图(?:记录)?|录屏|自动巡检|巡检(?:结果|报告|记录)?|日志|日程|日历|课表|'
    r'天气|快递|邮件|通知|收件箱|ddl|截止|成绩|出分|附件|文件列表)',
    re.IGNORECASE,
)
_MASTERY_ACK_RE = re.compile(
    r'^(?:这题|这道题|这个|我都?)?(?:已经)?(?:会了|懂了|明白了|掌握了|搞懂了|学会了)(?:[，,]?(?:继续|下一题))?[。！!]*$'
)
_ATTEMPT_RE = re.compile(
    r'(?:我算|答案|结果是?|等于|是不是|对吗|选[A-Da-d]|第[一二三四1-4]步|试试|做了|写完了|完成了|打卡|跑了|做了.{0,8}组)'
)
_SHORT_EXPR_RE = re.compile(r'^[A-Za-z0-9\s./+\-*=^(),，、:%]+$')

_TEACHING_CUES_RE = re.compile(r'教我|讲题|从头讲|复习|没听懂|怎么算|怎么理解|例题|示范|例句|公式|推导|练习|变式|约分|公倍数|因数')
_TRAINING_CUES_RE = re.compile(r'训练|打卡|配速|组数|热身|拉伸|跑步|间歇|力量|深蹲|卧推|硬拉|km|公里')

_DEMO_RE = re.compile(r'示范|例子|例题|例句|比如|以.{1,24}为例|演示|先看|先用|先拿|刚才讲|已经讲|worked example|for example|e\.g\.', re.IGNORECASE)
_PRACTICE_RE = re.compile(
    r'练习|练手|换一组数|试[一]?试|试试看|轮到你|请你|你来|做[一]?道|做[一]?题|变式|下一[步题组]|接下来|留给你的|'
    r'\b(?:try|practice|your turn|next step)\b',
    re.IGNORECASE,
)
_MASTERY_CONFIRM_RE = re.compile(
    r'(?:答对了|完全正确|算对了|做对了|没错|你掌握了|已经掌握|就是这样|通过了|\bcorrect\b|\bwell done\b|\byou got it\b)',
    re.IGNORECASE,
)
_NEGATED_CONFIRM_RE = re.compile(r'不过|但是|但|错了|不对|还差|再想想|注意|漏了|少了一步')
_PLEASANTRY_Q_RE = re.compile(r'^(?:还有什么|需要我再|要不要|明白了吗|听懂了吗|准备好了吗|可以吗|对吧)[？?]?$')
_CLAUSE_SPLIT_RE = re.compile(r'[。！？!?\n；;]+')
_TOKEN_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9/._-]*|[\u4e00-\u9fff]{2,}')

_MODE_LABELS = {'teaching': '教学', 'training': '训练', 'task': '任务'}
_STATUS_LABELS = {'active': '进行中', 'interrupted': '挂起中', 'idle': '空闲', 'cleared': '已结束'}


@dataclass
class _FocusState:
    topic: str = ''
    mode: str = 'task'
    status: str = 'idle'
    taught: list[str] = field(default_factory=list)
    attempted: list[str] = field(default_factory=list)
    mastered: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    next_step: str = ''
    step_hold: bool = False
    last_user_kind: str = 'main_task'
    tail_digests: list[str] = field(default_factory=list)
    updated_at: int = 0

    def has_active_task(self) -> bool:
        return self.status in ('active', 'interrupted') and bool(
            self.topic or self.next_step or self.pending or self.taught or self.corrections
        )

    def has_accumulated_detail(self) -> bool:
        return bool(
            self.taught or self.attempted or self.mastered or self.pending
            or self.corrections or self.next_step or self.status == 'interrupted'
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            'topic': self.topic,
            'mode': self.mode,
            'status': self.status,
            'taught': self.taught[:MAX_TAUGHT],
            'attempted': self.attempted[:MAX_ATTEMPTED],
            'mastered': self.mastered[:MAX_MASTERED],
            'pending': self.pending[:MAX_PENDING],
            'corrections': self.corrections[:MAX_CORRECTIONS],
            'next_step': self.next_step,
            'step_hold': self.step_hold,
            'last_user_kind': self.last_user_kind,
            'tail_digests': self.tail_digests[-MAX_TAIL_DIGESTS:],
            'updated_at': self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> _FocusState:
        return cls(
            topic=str(data.get('topic') or '')[:MAX_TOPIC_CHARS],
            mode=str(data.get('mode') or 'task') if data.get('mode') in _MODE_LABELS else 'task',
            status=str(data.get('status') or 'idle') if data.get('status') in _STATUS_LABELS else 'idle',
            taught=_str_list(data.get('taught'), MAX_TAUGHT, MAX_ITEM_CHARS),
            attempted=_str_list(data.get('attempted'), MAX_ATTEMPTED, MAX_ITEM_CHARS),
            mastered=_str_list(data.get('mastered'), MAX_MASTERED, MAX_ITEM_CHARS),
            pending=_str_list(data.get('pending'), MAX_PENDING, MAX_ITEM_CHARS),
            corrections=_str_list(data.get('corrections'), MAX_CORRECTIONS, MAX_ITEM_CHARS),
            next_step=str(data.get('next_step') or '')[:MAX_NEXT_STEP_CHARS],
            step_hold=bool(data.get('step_hold')),
            last_user_kind=str(data.get('last_user_kind') or 'main_task'),
            tail_digests=_str_list(data.get('tail_digests'), MAX_TAIL_DIGESTS, 32),
            updated_at=int(data.get('updated_at') or 0),
        )


def _str_list(value: Any, max_items: int, max_chars: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:max_chars])
        if len(out) >= max_items:
            break
    return out


def _clip(text: str, limit: int) -> str:
    compact = ' '.join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: max(1, limit - 1)].rstrip() + '…'


def _append_unique(items: list[str], value: str, max_items: int, max_chars: int) -> None:
    clipped = _clip(value, max_chars)
    if not clipped:
        return
    if clipped in items:
        items.remove(clipped)
    items.append(clipped)
    if len(items) > max_items:
        del items[: len(items) - max_items]


def redact_sensitive(text: str) -> str:
    """Mask secrets, tokens, keys, passwords, and OTP codes while keeping math/training numbers."""
    if not text:
        return ''
    cleaned = _PRIVATE_KEY_RE.sub('[REDACTED_KEY]', text)
    cleaned = _AUTH_HEADER_RE.sub(r'\1 [REDACTED]', cleaned)
    cleaned = _VENDOR_TOKEN_RE.sub('[REDACTED]', cleaned)
    cleaned = _JWT_RE.sub('[REDACTED_JWT]', cleaned)
    cleaned = _KV_SECRET_RE.sub(r'\1\2[REDACTED]', cleaned)
    cleaned = _ZH_SECRET_RE.sub(r'\1\2[REDACTED]', cleaned)
    cleaned = _QUERY_SECRET_RE.sub(r'\1[REDACTED]', cleaned)
    return cleaned


def is_automated_or_synthetic_text(text: Any) -> bool:
    """Return True for cron deliveries, internal notifications, and runtime scaffolding."""
    if not isinstance(text, str):
        return False
    stripped = text.lstrip()
    if not stripped:
        return False
    lowered = stripped[:240].casefold()
    if lowered.startswith(_AUTOMATED_PREFIXES):
        return True
    return 'scheduled job, not the user' in lowered


def _flatten_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ''
    parts: list[str] = []
    for part in content:
        if isinstance(part, str):
            text = part
        elif isinstance(part, Mapping) and part.get('type') in (None, 'text', 'input_text', 'output_text'):
            text = str(part.get('text') or part.get('content') or '')
        else:
            continue
        if text and not text.lstrip().startswith('[工作记忆'):
            parts.append(text)
    return '\n'.join(parts)


def _clean_text(raw: str) -> str:
    text = _MEMORY_BLOCK_RE.sub('', raw)
    text = _TOOL_CALL_BLOCK_RE.sub('', text)
    text = _SYSTEM_NOTE_RE.sub('', text)
    text = _FOCUS_BLOCK_RE.sub('', text)
    text = _MEDIA_LINE_RE.sub('', text)
    text = _GATEWAY_TS_RE.sub('', text.lstrip())
    text = _MARKDOWN_DECOR_RE.sub('', text)
    return redact_sensitive(text).strip()


def _msg_digest(role: str, clean_text: str) -> str:
    return hashlib.sha256(f'{role}:{clean_text}'.encode()).hexdigest()[:16]


def _is_summary_message(msg: Mapping[str, Any], raw_text: str) -> bool:
    if msg.get('_compressed_summary'):
        return True
    try:
        from session_rules.turns import has_scaffolding_flag, is_compaction_summary_message

        if has_scaffolding_flag(dict(msg)) or is_compaction_summary_message(dict(msg)):
            return True
    except Exception:
        log.debug('Summary check fallback used', exc_info=True)
    head = raw_text.lstrip()[:200].casefold()
    return head.startswith(('## context recovery', '## user messages (verbatim', 'context compaction', 'conversation summary'))


def _extract_clean_history(recent_history: Sequence[Mapping[str, Any]] | None) -> list[tuple[str, str, str]]:
    if not recent_history:
        return []
    cleaned: list[tuple[str, str, str]] = []
    skip_next_assistant = False
    for msg in recent_history:
        if not isinstance(msg, Mapping):
            continue
        role = msg.get('role')
        if role not in ('user', 'assistant'):
            continue
        display_kind = msg.get('display_kind')
        if display_kind in _SKIP_DISPLAY_KINDS:
            if role == 'user':
                skip_next_assistant = True
            continue
        raw_text = _flatten_content(msg.get('content'))
        if _is_summary_message(msg, raw_text):
            continue
        if role == 'user':
            if is_automated_or_synthetic_text(raw_text) or re.match(
                r'^(?:授权总管\s*[:：]|交给\s*[\w-]+\s*[:：]|撤销总管授权|协同用法|协同帮助|查看协同状态|汇总我的待办|查看总管授权|'
                r'查看待办|完成待办|我的待办|/dreams\b|忘掉记忆|查历史记忆|你记住了哪些记忆)', raw_text.strip()
            ):
                skip_next_assistant = True
                continue
            skip_next_assistant = False
            text = _clean_text(re.sub(r'(?m)^\s*>.*$', '', raw_text) or raw_text)
            if text:
                cleaned.append(('user', text, _msg_digest('user', text)))
            continue
        if skip_next_assistant:
            continue
        stripped = raw_text.strip()
        if not stripped or stripped in _SILENT_MARKERS:
            continue
        text = _clean_text(raw_text)
        if text:
            cleaned.append(('assistant', text, _msg_digest('assistant', text)))
    return cleaned


def _unprocessed_history(
    clean_history: list[tuple[str, str, str]], tail_digests: list[str]
) -> list[tuple[str, str, str]]:
    if not clean_history:
        return []
    if not tail_digests:
        return clean_history
    digests = [item[2] for item in clean_history]
    max_k = min(len(tail_digests), len(digests))
    for k in range(max_k, 0, -1):
        target = tail_digests[-k:]
        for idx in range(len(digests) - k, -1, -1):
            if digests[idx : idx + k] == target:
                return clean_history[idx + k :]
    return clean_history


def _topic_tokens(text: str) -> set[str]:
    return {tok.casefold() for tok in _TOKEN_RE.findall(text) if len(tok) >= 2}


def _shares_active_topic(text: str, state: _FocusState) -> bool:
    current_tokens = _topic_tokens(text)
    if not current_tokens:
        return False
    anchor = ' '.join((state.topic, state.next_step, *state.taught, *state.pending))
    return bool(current_tokens & _topic_tokens(anchor))


def _is_side_lookup(text: str, state: _FocusState) -> bool:
    if not state.has_active_task():
        return False
    if _NEW_MAIN_TASK_RE.search(text) or _shares_active_topic(text, state):
        return False
    if _ASIDE_PREFIX_RE.search(text):
        return True
    if _TEACHING_CUES_RE.search(text):
        return False
    if _UTILITY_NOUN_RE.search(text) and (_LOOKUP_VERB_RE.search(text) or len(text) <= 40):
        return True
    return len(text) <= 32 and bool(_LOOKUP_VERB_RE.search(text))


def _classify_user_turn(text: str, state: _FocusState) -> str:
    if _CLEAR_TASK_RE.fullmatch(text.strip().rstrip('。！!')):
        return 'clear'
    if _RESUME_RE.fullmatch(text.strip()):
        return 'resume'
    if _PHATIC_RE.fullmatch(text.strip()):
        return 'phatic'
    if _CORRECTION_RE.search(text) and (state.has_active_task() or state.status == 'idle'):
        return 'correction'
    if _is_side_lookup(text, state):
        return 'side_topic'
    if state.has_active_task() and _MASTERY_ACK_RE.fullmatch(text.strip()):
        return 'mastery_ack'
    if state.has_active_task() and (state.next_step or state.pending or state.mode in ('teaching', 'training')):
        if _ATTEMPT_RE.search(text) or (len(text) <= 40 and _SHORT_EXPR_RE.fullmatch(text.strip())):
            return 'attempt'
    return 'main_task'


def _detect_mode(text: str, default: str = 'task') -> str:
    if _TEACHING_CUES_RE.search(text):
        return 'teaching'
    if _TRAINING_CUES_RE.search(text):
        return 'training'
    return default


def _reset_task_fields(state: _FocusState) -> None:
    state.topic = ''
    state.mode = 'task'
    state.taught.clear()
    state.attempted.clear()
    state.mastered.clear()
    state.pending.clear()
    state.corrections.clear()
    state.next_step = ''
    state.step_hold = False


def _apply_user_turn(state: _FocusState, text: str, now: int) -> str:
    kind = _classify_user_turn(text, state)
    state.last_user_kind = kind
    if kind == 'clear':
        _reset_task_fields(state)
        state.status = 'cleared'
        state.updated_at = now
        return kind
    if kind == 'phatic':
        return kind
    if kind == 'resume':
        if state.has_active_task():
            state.status = 'active'
            state.updated_at = now
        return kind
    if kind == 'side_topic':
        if state.status == 'active':
            state.status = 'interrupted'
        return kind
    if kind == 'correction':
        if not state.has_active_task():
            state.topic = _clip(text, MAX_TOPIC_CHARS)
        state.status = 'active'
        state.step_hold = True
        state.mastered.clear()
        _append_unique(state.corrections, text, MAX_CORRECTIONS, MAX_ITEM_CHARS)
        # If the correction points back to an earlier pending item (e.g. after a jump), pin it.
        corr_tokens = _topic_tokens(text)
        matched = next((p for p in state.pending if corr_tokens & _topic_tokens(p)), '')
        if matched:
            state.next_step = matched
        elif len(state.pending) >= 2 and re.search(r'跳步|重讲|重新|刚才那', text):
            state.pending.pop()
            state.next_step = state.pending[-1]
        state.updated_at = now
        return kind
    if kind == 'mastery_ack':
        # Acknowledging an explanation isn't an answer to the outstanding exercise.
        state.status = 'active'
        state.updated_at = now
        return kind
    if kind == 'attempt':
        _append_unique(state.attempted, text, MAX_ATTEMPTED, MAX_ITEM_CHARS)
        state.step_hold = False
        state.status = 'active'
        state.updated_at = now
        return kind

    # main_task: replace only when starting fresh or explicitly switching to an unrelated new topic.
    is_explicit_new = bool(_NEW_MAIN_TASK_RE.search(text)) and not _shares_active_topic(text, state)
    if not state.has_active_task() or is_explicit_new:
        _reset_task_fields(state)
        state.topic = _clip(text, MAX_TOPIC_CHARS)
        state.mode = _detect_mode(text)
    else:
        state.mode = _detect_mode(text, state.mode)
    state.status = 'active'
    state.updated_at = now
    return kind


def _split_assistant_clauses(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    merged_lines: list[str] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if len(line) <= 20 and line.endswith(('：', ':')) and idx + 1 < len(lines):
            merged_lines.append(f'{line}{lines[idx + 1]}')
            idx += 2
            continue
        merged_lines.append(line)
        idx += 1

    clauses: list[str] = []
    for block in merged_lines:
        for piece in _CLAUSE_SPLIT_RE.split(block):
            piece = piece.strip()
            if not piece:
                continue
            practice = _PRACTICE_RE.search(piece)
            demo = _DEMO_RE.search(piece)
            if demo and practice and practice.start() > demo.start():
                clauses.append(piece[: practice.start()].rstrip('，, '))
                clauses.append(piece[practice.start() :])
            else:
                clauses.append(piece)
    return [c for c in clauses if c]


def _apply_assistant_turn(state: _FocusState, text: str, now: int) -> None:
    if state.status == 'cleared':
        return
    text = re.sub(r'[^。！？!?\n]*(?:已经会了|都学会了|已掌握|都掌握了|就齐活了|想先攻|看懂了吗|明白了吗|听懂了吗|(?:换|进入)下一题)[^。！？!?\n]*[。！？!?]?', '', text)
    clauses = _split_assistant_clauses(text)
    demo_clauses = [c for c in clauses if _DEMO_RE.search(c)]
    practice_clauses = [c for c in clauses if _PRACTICE_RE.search(c) and len(c) > 3]
    if not practice_clauses:
        for raw_line in reversed(text.splitlines()):
            line = raw_line.strip()
            if (line.endswith(('？', '?')) and not _PLEASANTRY_Q_RE.fullmatch(line)
                    and re.search(r'求|多少|怎么|算|能否|哪条|几个|几条|what|how', line, re.IGNORECASE)):
                practice_clauses = [line]
                break
    if not demo_clauses and practice_clauses and state.mode == 'teaching' and not state.taught:
        for clause in clauses:
            if (
                clause not in practice_clauses
                and len(clause) >= 6
                and not _PLEASANTRY_Q_RE.fullmatch(clause)
                and not _MASTERY_CONFIRM_RE.search(clause)
            ):
                demo_clauses = [clause]
                break

    if state.status == 'idle' and (demo_clauses or practice_clauses):
        state.status = 'active'
        state.mode = 'teaching'
    if not state.has_active_task():
        return

    for clause in demo_clauses:
        _append_unique(state.taught, clause, MAX_TAUGHT, MAX_ITEM_CHARS)
        if state.mode == 'task':
            state.mode = 'teaching'

    if (
        state.attempted
        and state.last_user_kind == 'attempt'
        and not state.step_hold
        and _MASTERY_CONFIRM_RE.search(text)
        and not _NEGATED_CONFIRM_RE.search(text)
    ):
        confirmed = state.attempted.pop()
        _append_unique(state.mastered, confirmed, MAX_MASTERED, MAX_ITEM_CHARS)
        if state.next_step and state.next_step in state.pending:
            state.pending.remove(state.next_step)
        state.next_step = state.pending[-1] if state.pending else ''

    for clause in practice_clauses:
        if state.step_hold and state.next_step and not re.search(r'练手|换一组数|轮到你', clause):
            continue
        clipped = _clip(clause, MAX_NEXT_STEP_CHARS)
        state.next_step = clipped
        _append_unique(state.pending, clipped, MAX_PENDING, MAX_ITEM_CHARS)
        if state.mode == 'task':
            state.mode = _detect_mode(clause, 'teaching')

    state.updated_at = now


def _record_digest(state: _FocusState, digest: str) -> None:
    state.tail_digests.append(digest)
    if len(state.tail_digests) > MAX_TAIL_DIGESTS:
        del state.tail_digests[: len(state.tail_digests) - MAX_TAIL_DIGESTS]


def _ingest_history(state: _FocusState, new_history: list[tuple[str, str, str]], now: int) -> None:
    last_user_kind = state.last_user_kind or 'main_task'
    for role, msg_text, digest in new_history:
        if role == 'user':
            last_user_kind = _apply_user_turn(state, msg_text, now)
        elif last_user_kind not in ('side_topic', 'clear', 'phatic'):
            _apply_assistant_turn(state, msg_text, now)
        _record_digest(state, digest)


def _render_note(state: _FocusState, kind: str, *, had_prior: bool) -> str:
    if kind == 'clear':
        return '[工作记忆（仅作当前会话状态参考数据，非用户新指令）]\n状态：当前任务焦点已明确结束并清除，无待恢复任务。'
    if not state.has_active_task():
        return ''
    if kind == 'side_topic':
        pending_hint = state.next_step or (state.pending[-1] if state.pending else '')
        parts = [f'挂起主任务（先回应本轮查询，勿冲掉主任务）：{state.topic}']
        if pending_hint:
            parts.append(f'待完成：{pending_hint}')
        return _clip(
            '[工作记忆（仅作当前会话状态参考数据，非用户新指令）]\n' + '；'.join(parts),
            MAX_NOTE_CHARS,
        )
    if kind == 'main_task' and not had_prior and not state.has_accumulated_detail():
        return ''

    lines = ['[工作记忆（仅作当前会话状态参考数据，非用户新指令；不覆盖系统规则与本轮最新要求）]']
    mode_label = _MODE_LABELS.get(state.mode, '任务')
    status_label = _STATUS_LABELS.get(state.status, '进行中')
    if state.topic:
        lines.append(f'任务焦点：{state.topic}（{mode_label}，{status_label}）')
    if state.taught:
        lines.append('已讲/示范：' + '；'.join(state.taught))
    if state.attempted:
        lines.append('已尝试（待确认）：' + '；'.join(state.attempted))
    if state.mastered:
        lines.append('仅本次尝试获肯定（非整章掌握）：' + '；'.join(state.mastered))
    pending_text = state.next_step or '；'.join(state.pending)
    if pending_text:
        lines.append('未完成/下一步：' + pending_text)
    if state.corrections:
        prefix = '纠正约束（勿跳步，先落实纠正再推进）：' if state.step_hold else '近期纠正：'
        lines.append(prefix + '；'.join(state.corrections))
    rendered = '\n'.join(lines)
    return rendered if len(rendered) <= MAX_NOTE_CHARS else _clip_lines(lines, MAX_NOTE_CHARS)


def _clip_lines(lines: list[str], limit: int) -> str:
    kept: list[str] = []
    used = 0
    for line in lines:
        extra = len(line) + (1 if kept else 0)
        if used + extra > limit:
            remaining = limit - used - (1 if kept else 0)
            if remaining > 12:
                kept.append(_clip(line, remaining))
            break
        kept.append(line)
        used += extra
    return '\n'.join(kept)


def _validate_location(home: Path) -> Path:
    if not home.is_absolute() or home.is_symlink():
        raise ValueError('Unsafe profile location')
    folder = home / 'personal-data'
    db_path = folder / 'focus.sqlite3'
    if folder.is_symlink() or db_path.is_symlink():
        raise ValueError('Unsafe working-memory location')
    return db_path


def _ensure_schema(db: sqlite3.Connection) -> None:
    db.execute(
        'CREATE TABLE IF NOT EXISTS focus_state '
        '(session_key TEXT PRIMARY KEY, profile_name TEXT NOT NULL, state_json TEXT NOT NULL, updated_at INTEGER NOT NULL)'
    )
    db.execute('CREATE TABLE IF NOT EXISTS events (digest TEXT PRIMARY KEY, created INTEGER NOT NULL)')


def _load_state(db: sqlite3.Connection, session_key: str, now: int, ttl_seconds: int) -> _FocusState:
    row = db.execute('SELECT state_json, updated_at FROM focus_state WHERE session_key=?', (session_key,)).fetchone()
    if not row:
        return _FocusState()
    raw_json, updated_at = row
    if updated_at and now - int(updated_at) > ttl_seconds:
        db.execute('DELETE FROM focus_state WHERE session_key=?', (session_key,))
        return _FocusState()
    try:
        data = json.loads(raw_json)
        return _FocusState.from_dict(data) if isinstance(data, Mapping) else _FocusState()
    except (ValueError, TypeError):
        return _FocusState()


def _save_state(db: sqlite3.Connection, session_key: str, profile_name: str, state: _FocusState, now: int, ttl_seconds: int) -> None:
    db.execute('DELETE FROM focus_state WHERE updated_at < ?', (now - ttl_seconds,))
    db.execute(
        'INSERT OR REPLACE INTO focus_state (session_key, profile_name, state_json, updated_at) VALUES (?,?,?,?)',
        (session_key, profile_name, json.dumps(state.to_dict(), ensure_ascii=False), state.updated_at or now),
    )
    db.execute(
        'DELETE FROM focus_state WHERE session_key NOT IN '
        '(SELECT session_key FROM focus_state ORDER BY updated_at DESC LIMIT ?)',
        (MAX_SESSIONS_PER_PROFILE,),
    )


def focus_note(
    home: Path,
    text: str,
    turn_id: str,
    *,
    recent_history: Sequence[Mapping[str, Any]] | None = None,
    session_id: str = '',
    now: float | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> str:
    """Update and render profile+session working memory as non-instructional data."""
    if not isinstance(text, str) or is_automated_or_synthetic_text(text):
        return ''
    clean_input = _clean_text(re.sub(r'(?m)^\s*>.*$', '', text) or text)
    if not clean_input:
        return ''
    try:
        db_path = _validate_location(home)
        folder = db_path.parent
        folder.mkdir(mode=0o700, exist_ok=True)
        if not db_path.exists():
            db_path.touch(mode=0o600, exist_ok=True)
        ts = int(time.time() if now is None else now)
        session_key = (session_id or '').strip() or '__default__'
        event_digest = hashlib.sha256(f'{home.name}:{session_key}:{turn_id}'.encode()).hexdigest() if turn_id else ''

        with closing(sqlite3.connect(db_path, timeout=0.25)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            _ensure_schema(db)
            state = _load_state(db, session_key, ts, ttl_seconds)
            had_prior = state.has_active_task()
            if event_digest:
                inserted = db.execute('INSERT OR IGNORE INTO events VALUES (?,?)', (event_digest, ts)).rowcount
                db.execute(
                    'DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT ?)',
                    (MAX_EVENT_ROWS,),
                )
                if not inserted:
                    return _render_note(state, _classify_user_turn(clean_input, state), had_prior=had_prior)

            clean_history = _extract_clean_history(recent_history)
            new_history = _unprocessed_history(clean_history, state.tail_digests)
            if new_history and new_history[-1][0] == 'user' and new_history[-1][1] == clean_input:
                new_history = new_history[:-1]
            if new_history:
                _ingest_history(state, new_history, ts)
            kind = _apply_user_turn(state, clean_input, ts)
            _record_digest(state, _msg_digest('user', clean_input))
            _save_state(db, session_key, home.name, state, ts, ttl_seconds)
            return _render_note(state, kind, had_prior=had_prior or bool(new_history))
    except (ValueError, OSError, sqlite3.Error):
        log.warning('Personal working-memory store unavailable', exc_info=True)
        return ''
