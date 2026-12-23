"""Per-turn dynamic teaching guidance for personal assistant chats."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .focus import is_automated_or_synthetic_text

MAX_NOTE_CHARS = 260

_GATEWAY_TS_RE = re.compile(r'^\[\d{4}-\d{2}-\d{2}[T ][^\]]{1,32}\]\s*')
_MEMORY_BLOCK_RE = re.compile(r'<\s*memory-context\s*>[\s\S]*?</\s*memory-context\s*>', re.IGNORECASE)
_FOCUS_BLOCK_RE = re.compile(r'\[工作记忆（[^\]]*\][\s\S]*?(?=\n\n|$)')
_SILENT_MARKERS = frozenset({'[SILENT]', 'SILENT', 'NO_REPLY', 'NO REPLY', '[静默]', '静默', '[沉默]', '沉默'})

_PHATIC_RE = re.compile(
    r'^(?:你好|您好|早上好|早安|午安|晚上好|晚安|谢谢|多谢|感谢|好的|好吧|收到|嗯+|哦+|在吗|ok|okay|thanks|thank you|hi|hello)[。！!~～？?]*$',
    re.IGNORECASE,
)

_QUOTE_LINE_RE = re.compile(r'^\s*[>》]+\s?(.*)$')
_QUOTE_HEADER_RE = re.compile(r'^\s*(?:引用|回复)\s*[：:]\s*(.*)$')

_SCHEDULE_SETUP_RE = re.compile(
    r'(?:(?:设|定|建|加|改|调整|取消|删|停)(?:一个|个|一下|到|为)?[^。\n]{0,20}(?:定时任务|cron|闹钟|日程|排期|提醒))'
    r'|(?:(?:把|将)[^。\n]{0,20}(?:定时任务|cron|闹钟|日程|排期|巡检|提醒)[^。\n]{0,16}(?:改|调|设|停|删|取消))'
    r'|(?:(?:每天|每日|每周|定期|定时|明[天早晚]|今晚|后天|周[一二三四五六日天]|\d{1,2}\s*[点时:：])[^。\n]{0,18}(?:提醒我|巡检|闹钟|排期|日程))'
    r'|(?:^(?:安排|制定|整理|查|看|列出)(?:一下|下)?[^。\n]{0,16}(?:排期|日程|定时任务|cron|工作任务|待办))',
    re.IGNORECASE,
)
_ADMIN_LOOKUP_RE = re.compile(
    r'(?:(?:查|看|问|列出)[^。\n]{0,20}(?:Canvas|公告|DDL|截止|作业|出分|附件|文件))'
    r'|(?:(?:把|将)[^。\n]{0,24}(?:发成?附件|导出附件|发我附件|放附件))',
    re.IGNORECASE,
)

_TEACH_ACTION_RE = re.compile(
    r'(?:教我|讲题|从头讲|讲透|讲明白|彻底讲清|完整推一遍|完整推算|带做|没听懂|听不懂|看不懂|搞不懂|我不懂|还是不懂|还是不会|'
    r'怎么算|怎么理解|怎么推导|复习地图|重要程度|高频考点|跳步|跟考场上的?图对应|一直说什么|再讲一遍|'
    r'(?<![a-zA-Z0-9_])(?:[a-zA-Z]\d*(?:\s*[,、和与/]\s*[a-zA-Z]\d*)*|[\u0370-\u03ff])\s*(?:是啥|是什么|代表啥|代表什么|啥意思|什么意思)|'
    r'(?:为啥|为什么)(?:还有|多了|冒出)\s*[a-zA-Z]\d*)',
    re.IGNORECASE,
)
_EXPLICIT_TEACH_RE = re.compile(
    r'(?:教我|讲题|从头讲|讲透|讲明白|彻底讲清|完整推一遍|完整推算|带做|复习|考场|真题|考点|复习地图|错题|推导|公式|例题|变式|知识点|'
    r'没听懂|听不懂|看不懂|搞不懂|我不懂|还是不懂|跳步|跟考场上的?图对应|再讲一遍|'
    r'同调|空环|betti|beta\s*_?\s*[012]|β\s*_?\s*[012]|'
    r'(?<![a-zA-Z0-9_])(?:[a-zA-Z]\d*(?:\s*[,、和与/]\s*[a-zA-Z]\d*)*|[\u0370-\u03ff])\s*(?:是啥|是什么|代表啥|代表什么|啥意思|什么意思)|'
    r'(?:为啥|为什么)(?:还有|多了|冒出)\s*[a-zA-Z]\d*)',
    re.IGNORECASE,
)
_STUDY_TOPIC_RE = re.compile(
    r'(?:复习|例题|真题|推导|公式|概念|考场|同调|betti|beta|β|空环|画图|会了|懂了|明白了|掌握了|继续|下一题|这题|这道题|这步|讲一下|怎么解|为什么)',
    re.IGNORECASE,
)

_CONFUSION_RE = re.compile(
    r'(?:我不懂|没听懂|听不懂|看不懂|搞不懂|还是不懂|还是不会|不明白|一头雾水|完全懵|听晕了|太抽象|这又是啥|那又是啥|'
    r'零基础|小白|教教我|不会算|不会啊|没太搞明白|说的这些都是啥|黑话|'
    r'(?:^|[\s，,。！？?!…])不懂(?:[，,。！？?!…]|$))'
)
_SYMBOL_QUESTION_RE = re.compile(
    r'(?:(?<![a-zA-Z0-9_])(?:[a-zA-Z]\d*(?:\s*[,、和与/]\s*[a-zA-Z]\d*)*|[\u0370-\u03ff])\s*(?:是啥|是什么|代表啥|代表什么|啥意思|什么意思|从哪来|哪来的|怎么来的))'
    r'|(?:(?:为啥|为什么)(?:还有|多了|冒出)\s*[a-zA-Z]\d*)'
    r'|(?:这又是啥|那又是啥|符号.{0,6}啥|下标)',
    re.IGNORECASE,
)
_DEEP_WALKTHROUGH_RE = re.compile(
    r'(?:讲透|讲彻底|彻底讲清|完整推一遍|从头到尾推|完整推算|全过程推一遍|按一张?图完整)'
)
_STEP_SKIP_RE = re.compile(r'(?:跳步|跳太快|太快了|怎么直接|怎么突然|凭空|这又是啥)')
_ANALOGY_DRIFT_RE = re.compile(
    r'(?:考场上的?图|跟.{0,10}图.{0,6}对应|对应起来|一直说什么|说什么纸|别用.{0,12}比喻|脱离原题|和原题对不上)'
)
_CORRECTION_RE = re.compile(
    r'(?:不对|错了|弄错了|搞错了|不是[，, ]|慢一点|慢点|重讲|重新讲|我问的是|我说的是|没回答到)'
)
_REVIEW_MAP_RE = re.compile(
    r'(?:复习地图|重要程度|高频考点|重点顺序|考点分布|考点汇总|怎么规划复习|先复习什么|先学什么|哪些必考|哪些稳考|稳考|考纲地图)'
)
_REPEAT_EXPLAIN_RE = re.compile(r'(?:再(?:给我|帮我)?讲一遍|重讲一遍|重新讲一遍)')
_MASTERY_CLAIM_RE = re.compile(r'(?:会了|懂了|明白了|掌握了|搞懂了|学会了)')
_NEGATED_MASTERY_RE = re.compile(r'(?:没听懂|听不懂|看不懂|搞不懂|我不懂|还是不懂|不明白|没掌握|没学会|不会)')
_BETTI_TOPOLOGY_RE = re.compile(
    r'(?:betti|beta\s*_?\s*[012]|β\s*_?\s*[012]|同调|空环|空腔|单纯形|边界算子|链复形|四边(?:形|以上)?|平面画图|平面图|r0\s*[,，/、 ]*\s*r1)',
    re.IGNORECASE,
)
_REMINDER_OR_ATTACHMENT_RE = re.compile(
    r'(?:提醒|ddl|截止|交作业|附件|导出|pdf|发文件|发给我|发我)',
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _TeachingSignals:
    confusion: bool = False
    symbol_question: bool = False
    deep_walkthrough: bool = False
    step_skip: bool = False
    analogy_drift: bool = False
    correction: bool = False
    quote_correction: bool = False
    review_map: bool = False
    repeat_explain: bool = False
    mastery_claim: bool = False
    betti_topology: bool = False
    reminder_or_attachment: bool = False

    def has_specialized(self) -> bool:
        return any((
            self.confusion,
            self.symbol_question,
            self.deep_walkthrough,
            self.correction,
            self.review_map,
            self.repeat_explain,
            self.mastery_claim,
            self.betti_topology,
        ))


def _is_safe_home(home: Path) -> bool:
    return (
        isinstance(home, Path)
        and home.is_absolute()
        and not home.is_symlink()
        and not home.parent.is_symlink()
    )


def _clean_input(raw: str) -> str:
    text = _MEMORY_BLOCK_RE.sub('', raw)
    text = _FOCUS_BLOCK_RE.sub('', text)
    text = _GATEWAY_TS_RE.sub('', text.lstrip())
    return text.strip()


def _split_quote_and_user(cleaned: str) -> tuple[str, str, str]:
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return '', '', ''

    quoted_lines: list[str] = []
    user_lines: list[str] = []
    saw_quote = False
    for line in lines:
        if match := _QUOTE_LINE_RE.match(line):
            saw_quote = True
            if body := match.group(1).strip():
                quoted_lines.append(body)
            continue
        user_lines.append(line)

    if saw_quote and user_lines:
        return '\n'.join(user_lines), '\n'.join(quoted_lines), user_lines[-1]

    if len(lines) >= 2 and (header := _QUOTE_HEADER_RE.match(lines[0])):
        quote_parts = [header.group(1).strip()] if header.group(1).strip() else []
        quote_parts.extend(lines[1:-1])
        return lines[-1], '\n'.join(quote_parts), lines[-1]

    prior = '\n'.join(lines[:-1]) if len(lines) >= 2 else ''
    return '\n'.join(lines), prior, lines[-1]


def _should_skip_turn(user_text: str, tail_text: str, *, is_study_bot: bool) -> bool:
    if not user_text or user_text in _SILENT_MARKERS:
        return True
    if _PHATIC_RE.fullmatch(user_text.strip()):
        return True

    has_teach_action = bool(_TEACH_ACTION_RE.search(user_text) or _TEACH_ACTION_RE.search(tail_text))
    if _SCHEDULE_SETUP_RE.search(user_text) and not has_teach_action:
        return True

    if is_study_bot:
        has_study_cue = has_teach_action or bool(_STUDY_TOPIC_RE.search(user_text))
        if not has_teach_action and re.search(r'考场在哪|查.{0,10}考场|查.{0,10}考表|几点考|座位号|查.{0,10}成绩|考试时间', user_text):
            return True
        if _ADMIN_LOOKUP_RE.search(user_text) and not has_study_cue:
            return True
        return False

    return not bool(_EXPLICIT_TEACH_RE.search(user_text) or _EXPLICIT_TEACH_RE.search(tail_text))


def _detect_signals(user_text: str, quoted_text: str, tail_text: str) -> _TeachingSignals:
    confusion = bool(_CONFUSION_RE.search(user_text) or _CONFUSION_RE.search(tail_text))
    symbol_q = bool(_SYMBOL_QUESTION_RE.search(user_text) or _SYMBOL_QUESTION_RE.search(tail_text))
    deep = bool(_DEEP_WALKTHROUGH_RE.search(user_text) or _DEEP_WALKTHROUGH_RE.search(tail_text))
    step_skip = bool(_STEP_SKIP_RE.search(user_text) or _STEP_SKIP_RE.search(tail_text))
    analogy_drift = bool(_ANALOGY_DRIFT_RE.search(user_text) or _ANALOGY_DRIFT_RE.search(tail_text))
    correction = step_skip or analogy_drift or bool(
        _CORRECTION_RE.search(tail_text) or _CORRECTION_RE.search(user_text)
    )
    quote_correction = bool(quoted_text) and (correction or confusion or symbol_q)
    review_map = bool(_REVIEW_MAP_RE.search(user_text) or _REVIEW_MAP_RE.search(tail_text))
    repeat_explain = bool(_REPEAT_EXPLAIN_RE.search(user_text) or _REPEAT_EXPLAIN_RE.search(tail_text))

    check_mastery_on = tail_text if quoted_text else user_text
    mastery_claim = (
        not repeat_explain
        and not confusion
        and not correction
        and bool(_MASTERY_CLAIM_RE.search(check_mastery_on))
        and not _NEGATED_MASTERY_RE.search(check_mastery_on)
    )
    combined_domain = f'{user_text}\n{quoted_text}'
    betti_topology = bool(_BETTI_TOPOLOGY_RE.search(combined_domain))
    reminder_or_attachment = bool(_REMINDER_OR_ATTACHMENT_RE.search(user_text))

    return _TeachingSignals(
        confusion=confusion,
        symbol_question=symbol_q,
        deep_walkthrough=deep,
        step_skip=step_skip,
        analogy_drift=analogy_drift,
        correction=correction,
        quote_correction=quote_correction,
        review_map=review_map,
        repeat_explain=repeat_explain,
        mastery_claim=mastery_claim,
        betti_topology=betti_topology,
        reminder_or_attachment=reminder_or_attachment,
    )


def _join_within_limit(clauses: list[str], limit: int) -> str:
    """Join sentences cleanly within ``limit`` without cutting mid-clause."""
    out = ''
    for clause in clauses:
        if not clause:
            continue
        candidate = f'{out}{clause}'
        if len(candidate) <= limit:
            out = candidate
        elif not out:
            return clause[: max(1, limit - 1)].rstrip() + '…'
        else:
            break
    return out


def _compose_note(signals: _TeachingSignals) -> str:
    clauses: list[str] = []
    if signals.reminder_or_attachment:
        clauses.append('同轮提醒或附件需求照常一并交付。')

    if signals.repeat_explain:
        clauses.append('“行懂了再讲一遍”不算掌握，勿标已会。')

    if signals.deep_walkthrough:
        clauses.append('按同一张图从头到尾完整推算，指认符号与数值来源，勿缩短或强行一问一答。')
    elif signals.confusion or signals.symbol_question or signals.repeat_explain:
        clauses.append('勿缩短必要步骤或强行一问一答。只解所问，不推全章。对照同一道考场题指认符号和下标，解释概念用途，演示数值从哪来再代入。先指图上能看见、能数的对象，再命名；不用新名词解释旧名词。讲到这里就停，不换题。')
        if signals.symbol_question:
            clauses.append('用三五个短句或几行对应关系；别引入没问的下标、定理或新公式。')

    if signals.confusion and not signals.symbol_question:
        clauses.append('从零基础出发；先说这题要找什么，紧贴原题，不再造比喻、术语或口诀。')
    if signals.analogy_drift:
        clauses.append('停用脱离原题的比喻，直接对应考场原图与原题符号。')

    if signals.correction and not signals.deep_walkthrough:
        clauses.append('普通纠正只解眼前这一步卡点，不跳步、不跳章。')
    elif signals.quote_correction and not (signals.confusion or signals.symbol_question):
        clauses.append('紧扣引用片段中的具体卡点作答。')

    if signals.review_map:
        clauses.append(
            '按重要程度建复习地图：分清真题证据与猜测，禁把“稳考”当通用结论或硬编码题号；'
            '先知识点再带做，不假设掌握（未回答/cron/已讲过/再讲一遍/无证据“会了”均不算）。'
        )
    elif signals.mastery_claim:
        clauses.append(
            '未回答、cron、已讲过与无证据“会了”均不算掌握；修正前后确认“会了”须有具体解题或推导证据。'
        )

    if signals.betti_topology:
        clauses.append('r 是边界矩阵的秩，即独立贡献的个数，不是消耗量；点没有边界。每接通两块就少一块，用题目数字数一遍。禁把四边以上一律算独立空环，禁因平面画图直接判 beta2=0。')

    if not signals.has_specialized():
        clauses.append(
            '对照考题按符号→用途→数值来源→代入推进，勿强行一问一答、勿跳章；'
            '先知识点再带做，未回答/cron/已讲过/“行懂了再讲一遍”/无证据“会了”不算掌握，禁把“稳考”当通用结论。'
        )

    return _join_within_limit(clauses, MAX_NOTE_CHARS)


def teaching_note(home: Path, text: str, turn_id: str) -> str:
    """Return short, per-turn dynamic teaching guidance when teaching mode applies."""
    del turn_id
    if not _is_safe_home(home) or not isinstance(text, str):
        return ''
    if is_automated_or_synthetic_text(text):
        return ''
    cleaned = _clean_input(text)
    if not cleaned or is_automated_or_synthetic_text(cleaned):
        return ''

    user_text, quoted_text, tail_text = _split_quote_and_user(cleaned)
    is_study_bot = home.name == 'study-assistant'
    if _should_skip_turn(user_text, tail_text, is_study_bot=is_study_bot):
        return ''

    signals = _detect_signals(user_text, quoted_text, tail_text)
    return _compose_note(signals) or '先解释本题用途，给出同一例子的具体依据，不跳步或擅自换题。'
