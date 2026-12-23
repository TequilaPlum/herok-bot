"""Behavior contracts for per-turn dynamic teaching guidance."""

from pathlib import Path

from personal_pack.assistant.teaching import MAX_NOTE_CHARS, teaching_note


def _homes(tmp_path: Path) -> tuple[Path, Path]:
    study = tmp_path / 'profiles' / 'study-assistant'
    other = tmp_path / 'profiles' / 'default'
    study.mkdir(parents=True)
    other.mkdir(parents=True)
    return study, other


def test_activation_gating_and_ordinary_schedules_stay_silent(tmp_path: Path) -> None:
    study, other = _homes(tmp_path)

    # Ordinary schedules, cron setups, general tasks, and synthetic messages must not activate.
    silent_on_other = (
        '每天早上9点提醒我喝水',
        '帮我建一个每周一巡检的定时任务',
        '帮我安排下周的工作排期',
        '帮我写一个统计日志的 Python 脚本',
        '帮我设一个每天9点提醒我复习高数的定时任务',
        '这个接口报错404是什么原因',
        '你好',
    )
    for idx, msg in enumerate(silent_on_other):
        assert teaching_note(other, msg, f'o-{idx}') == '', msg

    silent_on_study = (
        '[cronjob canvas-proactive-check] 检查 Canvas 最新动态',
        '[2026-12-15 09:30:00] [cronjob canvas-daily-ddl] 检查 DDL',
        'Scheduled job, not the user: run check',
        '明天上午9点提醒我交作业',
        '把 Canvas 巡检排期改到每天8点',
        '查一下这周 Canvas 有没有新公告和 DDL',
        '把刚才的文件发附件给我',
        '谢谢',
    )
    for idx, msg in enumerate(silent_on_study):
        assert teaching_note(study, msg, f's-{idx}') == '', msg

    # Explicit teaching requests activate on non-study bots too.
    for idx, msg in enumerate((
        '教我怎么算这个矩阵的秩',
        '我不懂这个公式里的符号怎么代入',
        '请帮我讲透这个拓扑图',
        '按重要程度建一个复习地图',
    )):
        note = teaching_note(other, msg, f't-{idx}')
        assert note and len(note) <= MAX_NOTE_CHARS

    # Unsafe paths return empty string cleanly.
    assert teaching_note(Path('relative/study-assistant'), '我不懂', 'rel') == ''
    link = tmp_path / 'profiles' / 'symlink-study'
    link.symlink_to(study)
    assert teaching_note(link, '我不懂', 'sym') == ''


def test_confusion_expands_on_same_exam_problem_without_forced_qa(tmp_path: Path) -> None:
    study, other = _homes(tmp_path)

    for home in (study, other):
        prompt = '我不懂' if home == study else '我不懂这道考场题的公式'
        note = teaching_note(home, prompt, 'conf-1')
        assert note and len(note) <= MAX_NOTE_CHARS
        assert '勿缩短' in note
        assert '一问一答' in note
        assert '考场题' in note
        assert '指认符号' in note
        assert '概念用途' in note
        assert '数值从哪来' in note
        assert '代入' in note


def test_deep_walkthrough_vs_ordinary_correction_scope(tmp_path: Path) -> None:
    study, _ = _homes(tmp_path)

    deep = teaching_note(study, '请按图给我讲透这题的推导过程', 'deep-1')
    assert deep and len(deep) <= MAX_NOTE_CHARS
    assert '同一张图' in deep
    assert '完整推算' in deep
    assert '只解眼前这一步' not in deep

    step_fix = teaching_note(study, '不对，这里太快了，再慢一点', 'corr-1')
    assert step_fix and len(step_fix) <= MAX_NOTE_CHARS
    assert '眼前这一步' in step_fix
    assert '不跳步' in step_fix
    assert '不跳章' in step_fix


def test_multiline_quote_ending_corrections(tmp_path: Path) -> None:
    study, other = _homes(tmp_path)

    case_jump = (
        '> 我们直接看边界算子的零空间，把线性无关部分消掉。\n'
        '> 接着跳到高维情形即可。\n'
        '这又是啥啊…为什么老是跳步'
    )
    note_jump = teaching_note(study, case_jump, 'q-1')
    assert note_jump and len(note_jump) <= MAX_NOTE_CHARS
    assert '眼前这一步' in note_jump
    assert '不跳步' in note_jump
    assert '指认符号' in note_jump

    case_symbols = (
        '> 由维度公式可得 m - r = r0 - r1 + r2\n'
        'm是啥啊？？？r是啥啊？？？为啥还有r0r1r2'
    )
    for home in (study, other):
        note_sym = teaching_note(home, case_symbols, 'q-2')
        assert note_sym and len(note_sym) <= MAX_NOTE_CHARS
        assert '指认符号' in note_sym
        assert '数值从哪来' in note_sym
        assert '一问一答' in note_sym

    # Also support multi-line pasted context without '>' prefix.
    case_analogy = (
        '你可以把曲面想象成一张折起来的纸，再铺到平面上看。\n'
        '这样平面画图就很容易得出 beta2=0。\n'
        '不是，你跟考场上的图对应起来啊，你一直说什么纸啥的'
    )
    note_analogy = teaching_note(study, case_analogy, 'q-3')
    assert note_analogy and len(note_analogy) <= MAX_NOTE_CHARS
    assert '停用脱离原题的比喻' in note_analogy
    assert '考场原图' in note_analogy
    assert '眼前这一步' in note_analogy
    assert 'beta2=0' in note_analogy

    # Quoted assistant text saying "掌握了" or "每天9点提醒" must not leak into user intent.
    quoted_noise = (
        '> 你已经掌握了这部分，每天9点提醒你休息。\n'
        '你好'
    )
    assert teaching_note(study, quoted_noise, 'q-4') == ''


def test_revisit_does_not_promote_a_demo_or_a_rhetorical_question(tmp_path):
    from personal_pack.assistant.turn import personal_note

    study, _ = _homes(tmp_path)
    root = study.parent.parent
    (root / 'personal-data').mkdir(exist_ok=True)
    (root / 'personal-data' / 'assistant-v1').touch()
    history = [
        {'role': 'user', 'content': '复习网络，带我算图里的六个点'},
        {'role': 'assistant', 'content': '先看点。全连通所以 r1=5。这章已经会了，下一题？'},
    ]
    note = personal_note(study, '行，懂了，哪道题再给我讲一遍', '1', recent_history=history, session_id='s')
    assert '不算掌握' in note and '这章已经会了' not in note
    note = personal_note(study, 'm是啥啊？？？r是啥啊？？？为啥还有r0r1r2', '2', session_id='s')
    assert '接通两块' in note and '指认符号' in note and '已确认掌握' not in note
    assert '链群' not in note and '未完成/下一步' not in note


def test_review_map_and_mastery_evidence_discipline(tmp_path: Path) -> None:
    study, other = _homes(tmp_path)

    for home in (study, other):
        rmap = teaching_note(home, '帮我按重要程度建一个复习地图，哪些稳考？', 'map-1')
        assert rmap and len(rmap) <= MAX_NOTE_CHARS
        assert '真题证据' in rmap and '猜测' in rmap
        assert '先知识点再带做' in rmap
        assert '稳考' in rmap
        assert '硬编码题号' in rmap

    repeat = teaching_note(study, '行懂了再讲一遍', 'rep-1')
    assert repeat and len(repeat) <= MAX_NOTE_CHARS
    assert '不算掌握' in repeat
    assert '勿标已会' in repeat
    assert '指认符号' in repeat

    bare_claim = teaching_note(study, '会了', 'claim-1')
    assert bare_claim and len(bare_claim) <= MAX_NOTE_CHARS
    assert '未回答' in bare_claim
    assert 'cron' in bare_claim
    assert '已讲过' in bare_claim
    assert '证据' in bare_claim


def test_betti_topology_guardrails_and_non_conflict_length_cap(tmp_path: Path) -> None:
    study, _ = _homes(tmp_path)

    betti_note = teaching_note(study, '四边以上的环是不是都是独立空环？平面画图是不是 beta2=0？', 'betti-1')
    assert betti_note and len(betti_note) <= MAX_NOTE_CHARS
    assert '四边以上' in betti_note
    assert '独立空环' in betti_note
    assert '平面画图' in betti_note
    assert 'beta2=0' in betti_note

    # Mixed teaching + reminder + attachment request stays concise and non-conflicting.
    mixed = teaching_note(
        study,
        '> 四边以上都算空环，平面画图 beta2=0\n'
        '不是，这又是啥啊为什么老是跳步？顺便按重要程度建复习地图，行懂了再讲一遍，记得提醒我DDL并把完整版放附件',
        'mix-1',
    )
    assert mixed
    assert len(mixed) <= MAX_NOTE_CHARS
    assert '不算掌握' in mixed
    assert '提醒' in mixed or '附件' in mixed
