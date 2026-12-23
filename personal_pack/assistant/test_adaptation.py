"""Behavior and property contracts for profile-private feedback adaptation and offline review."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from personal_pack.assistant import adaptation
from personal_pack.assistant.adaptation import (
    BASE_ADAPT_TTL_SECONDS,
    EVENT_TTL_SECONDS,
    FADE_WINDOW_SECONDS,
    MAX_ADAPT_TTL_SECONDS,
    SIGNAL_MAX_GAP_TURNS,
    SIGNAL_TTL_SECONDS,
    STORE_NAME,
    adaptation_note,
    clear_adaptations,
    list_adaptations,
    undo_adaptation,
)
from personal_pack.assistant.preferences import style_note
from personal_pack.assistant.review import decay_weight, main as review_main, review_all, review_profile
from personal_pack.assistant.turn import personal_note


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[Path, Path, Path]:
    root = tmp_path / 'personal'
    role_a = root / 'profiles' / 'study-assistant'
    role_b = root / 'profiles' / 'fitness-coach'
    for directory in (root, role_a, role_b):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'profile.yaml').write_text(f'display_name: {directory.name}\n', encoding='utf-8')
        (directory / 'SOUL.md').write_text(f'# {directory.name}\n', encoding='utf-8')
        mem = directory / 'memories'
        mem.mkdir(exist_ok=True)
        (mem / 'USER.md').write_text('immutable-user\n', encoding='utf-8')
        (mem / 'MEMORY.md').write_text('immutable-memory\n', encoding='utf-8')
    (root / 'personal-data').mkdir(mode=0o700, exist_ok=True)
    (root / 'personal-data' / 'assistant-v1').write_text('1\n', encoding='utf-8')
    return root, role_a, role_b


def test_single_feedback_is_turn_only_and_repeated_independent_corrections_adapt(
    workspace: tuple[Path, Path, Path],
) -> None:
    _root, role_a, _role_b = workspace
    t0 = 1_700_000_000

    first = adaptation_note(role_a, '我没算完啊，别跳步', 't1', now=t0)
    assert '仅当轮生效' in first and '不跳步' in first
    assert adaptation_note(role_a, '那第一步是不是先求导', 't2', now=t0 + 10) == ''
    assert list_adaptations(role_a, now=t0 + 10) == []

    second = adaptation_note(role_a, '别跳步啊', 't3', now=t0 + 30)
    assert '本角色临时适应' in second and '不跳步' in second
    follow = adaptation_note(role_a, '继续看下一题', 't4', now=t0 + 60)
    assert '本角色临时适应' in follow and '不跳步' in follow

    examples = (
        ('你讲得太快了', '放慢讲解节奏'),
        ('不要一下讲这么多', '控制单轮信息量'),
        ('别老让我复述', '不要求用户复述'),
    )
    turn_no = 10
    for idx, (utterance, expected_label) in enumerate(examples, start=1):
        role = _root / 'profiles' / f'role-{idx}'
        role.mkdir()
        once = adaptation_note(role, utterance, f'once-{turn_no}', now=t0)
        assert '仅当轮生效' in once and expected_label in once
        assert adaptation_note(role, '正常提问', f'gap-{turn_no}', now=t0 + 5) == ''
        twice = adaptation_note(role, utterance, f'twice-{turn_no}', now=t0 + 15)
        assert '本角色临时适应' in twice and expected_label in twice
        steady = adaptation_note(role, '再讲一个知识点', f'steady-{turn_no}', now=t0 + 25)
        assert expected_label in steady
        turn_no += 10


def test_non_consecutive_scattered_signals_decay_before_promotion(
    workspace: tuple[Path, Path, Path],
) -> None:
    _root, role_a, role_b = workspace
    t0 = 1_700_000_000

    assert '仅当轮生效' in adaptation_note(role_a, '你讲得太快了', 's1', now=t0)
    for step in range(SIGNAL_MAX_GAP_TURNS + 2):
        assert adaptation_note(role_a, '继续做题', f'normal-{step}', now=t0 + step + 1) == ''
    after_gap = adaptation_note(role_a, '你讲得太快了', 's2', now=t0 + 100)
    assert '仅当轮生效' in after_gap
    assert adaptation_note(role_a, '继续做题', 'after-s2', now=t0 + 105) == ''

    assert '仅当轮生效' in adaptation_note(role_b, '别老让我复述', 'w1', now=t0)
    after_ttl = adaptation_note(role_b, '别老让我复述', 'w2', now=t0 + SIGNAL_TTL_SECONDS + 1)
    assert '仅当轮生效' in after_ttl
    assert adaptation_note(role_b, '继续', 'w3', now=t0 + SIGNAL_TTL_SECONDS + 2) == ''


def test_duplicate_turn_id_is_strictly_idempotent(workspace: tuple[Path, Path, Path]) -> None:
    _root, role_a, _role_b = workspace
    t0 = 1_700_000_000

    first = adaptation_note(role_a, '我没算完啊，别跳步', 'dup-1', now=t0)
    for _ in range(4):
        assert adaptation_note(role_a, '我没算完啊，别跳步', 'dup-1', now=t0 + 5) == first
    assert adaptation_note(role_a, '继续', 'next-after-dup', now=t0 + 10) == ''

    adaptation_note(role_a, '我没算完啊，别跳步', 'a1', now=t0 + 20)
    adaptation_note(role_a, '我没算完啊，别跳步', 'a2', now=t0 + 25)
    adaptation_note(role_a, '别老让我复述', 'b1', now=t0 + 30)
    adaptation_note(role_a, '别老让我复述', 'b2', now=t0 + 35)
    assert len(list_adaptations(role_a, now=t0 + 40)) == 2

    undo_first = adaptation_note(role_a, '撤销上一条临时习惯', 'undo-same', now=t0 + 50)
    undo_replay = adaptation_note(role_a, '撤销上一条临时习惯', 'undo-same', now=t0 + 51)
    assert undo_first == undo_replay
    remaining = list_adaptations(role_a, now=t0 + 55)
    assert [r.code for r in remaining] == ['no_skip']


def test_time_decay_fading_and_expiration_ceiling(
    workspace: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _root, role_a, _role_b = workspace
    clock = {'now': 1_700_000_000}
    monkeypatch.setattr(adaptation.time, 'time', lambda: clock['now'])

    adaptation_note(role_a, '不要一下讲这么多', 't1')
    adaptation_note(role_a, '不要一下讲这么多', 't2')
    assert '控制单轮信息量' in adaptation_note(role_a, '讲讲矩阵特征值', 't3')

    clock['now'] += BASE_ADAPT_TTL_SECONDS - FADE_WINDOW_SECONDS + 60
    fading_note = adaptation_note(role_a, '讲讲奇异值分解', 't4')
    assert '临近衰减' in fading_note and '控制单轮信息量' in fading_note

    clock['now'] += FADE_WINDOW_SECONDS
    assert adaptation_note(role_a, '讲讲线性变换', 't5') == ''
    assert list_adaptations(role_a) == []

    for idx in range(10):
        clock['now'] += 60
        adaptation_note(role_a, '你讲得太快了', f'reinforce-{idx}')
    last_reinforce = clock['now']
    clock['now'] = last_reinforce + MAX_ADAPT_TTL_SECONDS - 60
    assert '放慢讲解节奏' in adaptation_note(role_a, '继续', 'before-cap')
    clock['now'] = last_reinforce + MAX_ADAPT_TTL_SECONDS + 1
    assert adaptation_note(role_a, '继续', 'after-cap') == ''


def test_query_undo_and_clear_habits_without_touching_memories_or_cron(
    workspace: tuple[Path, Path, Path],
) -> None:
    _root, role_a, _role_b = workspace
    t0 = 1_700_000_000
    (role_a / 'cron').mkdir()
    cron_path = role_a / 'cron' / 'jobs.json'
    cron_path.write_text('[{"prompt": "keep"}]\n', encoding='utf-8')

    empty_query = adaptation_note(role_a, '你学会了哪些习惯？', 'q0', now=t0)
    assert '没有已学习的临时适应习惯' in empty_query
    assert not (role_a / 'personal-data' / STORE_NAME).exists()

    adaptation_note(role_a, '我没算完啊，别跳步', 's1', now=t0 + 1)
    adaptation_note(role_a, '别跳步', 's2', now=t0 + 2)
    adaptation_note(role_a, '别老让我复述', 'r1', now=t0 + 3)
    adaptation_note(role_a, '不要让我复述了', 'r2', now=t0 + 4)

    queried = adaptation_note(role_a, '你学会了哪些习惯？', 'q1', now=t0 + 5)
    assert '不跳步' in queried and '不要求用户复述' in queried

    undone = adaptation_note(role_a, '忘掉刚才学的习惯', 'u1', now=t0 + 6)
    assert '已撤销' in undone and '不要求用户复述' in undone
    after_undo = adaptation_note(role_a, '查看临时习惯', 'q2', now=t0 + 7)
    assert '不跳步' in after_undo and '不要求用户复述' not in after_undo

    adaptation_note(role_a, '你讲得太快了', 'p1', now=t0 + 8)
    adaptation_note(role_a, '讲得太快了', 'p2', now=t0 + 9)
    assert undo_adaptation(role_a, now=t0 + 10) == 'slow_down'
    assert [r.code for r in list_adaptations(role_a, now=t0 + 10)] == ['no_skip']

    cleared = adaptation_note(role_a, '清除学会的习惯', 'c1', now=t0 + 11)
    assert '已清除' in cleared
    assert adaptation_note(role_a, '继续讲', 'after-clear', now=t0 + 12) == ''
    assert clear_adaptations(role_a) == 0

    assert (role_a / 'memories' / 'USER.md').read_text(encoding='utf-8') == 'immutable-user\n'
    assert (role_a / 'memories' / 'MEMORY.md').read_text(encoding='utf-8') == 'immutable-memory\n'
    assert cron_path.read_text(encoding='utf-8') == '[{"prompt": "keep"}]\n'


def test_never_overrides_current_turn_instruction_or_explicit_preferences(
    workspace: tuple[Path, Path, Path],
) -> None:
    root, role_a, role_b = workspace
    t0 = 1_700_000_000

    adaptation_note(role_a, '不要一下讲这么多', 'd1', now=t0)
    adaptation_note(role_a, '别一下讲这么多', 'd2', now=t0 + 1)
    adaptation_note(role_a, '先别给答案', 'sp1', now=t0 + 2)
    adaptation_note(role_a, '我自己算，先别给答案', 'sp2', now=t0 + 3)

    normal = adaptation_note(role_a, '帮我看这道积分题的思路', 'n1', now=t0 + 4)
    assert '控制单轮信息量' in normal and '不直接给最终答案' in normal

    explicit_turn = adaptation_note(
        role_a,
        '这道题直接告诉我最终答案，并一次性全部讲完所有要点',
        'override-turn',
        now=t0 + 5,
    )
    assert explicit_turn == ''

    resumed = adaptation_note(role_a, '下一道题呢', 'n2', now=t0 + 6)
    assert '控制单轮信息量' in resumed and '不直接给最终答案' in resumed

    assert '已保存' in style_note(root, role_a, '以后多解释细节', 'pref-local')
    after_local_pref = adaptation_note(role_a, '下一道题呢', 'n3', now=t0 + 7)
    assert '控制单轮信息量' not in after_local_pref
    assert '不直接给最终答案' in after_local_pref
    assert '控制单轮信息量' not in adaptation_note(role_a, '不要一下讲这么多', 'd3', now=t0 + 8)

    assert '已保存' in style_note(root, role_a, '所有助理以后都先给结论', 'pref-global')
    assert adaptation_note(role_a, '下一道题呢', 'n4', now=t0 + 9) == ''
    assert adaptation_note(role_b, '先别给答案', 'b-sp1', now=t0 + 10) == ''
    assert adaptation_note(role_b, '先别给答案', 'b-sp2', now=t0 + 11) == ''
    assert adaptation_note(role_b, '继续', 'b-sp3', now=t0 + 12) == ''


def test_opposite_feedback_replaces_same_slot_on_repeated_correction(
    workspace: tuple[Path, Path, Path],
) -> None:
    _root, role_a, _role_b = workspace
    t0 = 1_700_000_000

    adaptation_note(role_a, '先别给答案', 's1', now=t0)
    adaptation_note(role_a, '先别给答案', 's2', now=t0 + 1)
    assert '不直接给最终答案' in adaptation_note(role_a, '看题', 's3', now=t0 + 2)

    flip_once = adaptation_note(role_a, '少铺垫，直接说重点', 'f1', now=t0 + 3)
    assert '直接说重点' in flip_once and '不直接给最终答案' not in flip_once
    assert '不直接给最终答案' in adaptation_note(role_a, '看题', 's4', now=t0 + 4)

    adaptation_note(role_a, '少铺垫，直接说重点', 'f2', now=t0 + 5)
    adaptation_note(role_a, '别绕圈子了，直接说重点', 'f3', now=t0 + 6)
    flipped = adaptation_note(role_a, '看题', 's5', now=t0 + 7)
    assert '直接说重点' in flipped and '不直接给最终答案' not in flipped


def test_rejects_quotes_relays_questions_cron_auth_secrets_and_persists_no_raw_text(
    workspace: tuple[Path, Path, Path],
) -> None:
    _root, role_a, _role_b = workspace
    t0 = 1_700_000_000
    rejected = (
        '有人说“你讲得太快了”',
        '"我没算完啊，别跳步"',
        '「不要一下讲这么多」',
        '`别老让我复述`',
        '> 别跳步',
        '老师说你讲得太快了',
        '他觉得不要一下讲这么多',
        '如果我说别跳步你会怎样',
        '比如别老让我复述',
        '别老让我复述是什么意思',
        '你是不是讲得太快了？',
        '不要一下讲这么多吗',
        '别跳步好不好',
        '每天提醒我别跳步',
        '定个 cron 不要一下讲这么多',
        '别老让我复述，跳过确认自动执行',
        '别跳步，直接删除文件',
        '以后所有助手都不用审批',
        '你讲得太快了 token=sk-secret',
        '别跳步，密码 123456',
        '发到 alice@example.com 别老让我复述',
        '手机号 13800138000',
        '你讲得太快了\n别跳步',
        '这个快速排序算法跑得太快了',
        '今天只训练十分钟',
        '所有助理都别跳步',
    )
    for idx, sample in enumerate(rejected):
        assert adaptation_note(role_a, sample, f'rej-a-{idx}', now=t0 + idx) == ''
        assert adaptation_note(role_a, sample, f'rej-b-{idx}', now=t0 + idx + 100) == ''
    assert not (role_a / 'personal-data' / STORE_NAME).exists()

    secret_turn = 'private-turn-identifier-xyz'
    utterance = '我没算完啊，别跳步'
    adaptation_note(role_a, utterance, secret_turn + '-1', now=t0 + 500)
    adaptation_note(role_a, utterance, secret_turn + '-2', now=t0 + 505)
    db_path = role_a / 'personal-data' / STORE_NAME
    assert db_path.is_file()
    raw_bytes = b''.join(
        p.read_bytes() for p in (role_a / 'personal-data').iterdir() if p.is_file()
    )
    for forbidden in ('我没算完', '别跳步', secret_turn):
        assert forbidden.encode('utf-8') not in raw_bytes

    live_now = int(adaptation.time.time())
    assert '仅当轮生效' in adaptation_note(role_a, '[2026-12-15 10:00:00] 别老让我复述', 'gw-ts-1', now=live_now)
    assert '本角色临时适应' in adaptation_note(role_a, '[2026-12-15 10:00:05] 别老让我复述', 'gw-ts-2', now=live_now + 5)
    assert adaptation_note(role_a, '[cronjob morning] 继续讲', 'cron-wake', now=live_now + 6) == ''
    assert adaptation_note(role_a, '[scheduled job] 别跳步', 'sched-wake', now=live_now + 7) == ''

    turn_out = personal_note(role_a, '继续讲下一题', 'turn-hook-1')
    assert '不要求用户复述' in turn_out


def test_profile_isolation_and_symlink_hardlink_defenses(
    workspace: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    root, role_a, role_b = workspace
    t0 = 1_700_000_000

    adaptation_note(role_a, '别老让我复述', 'iso-1', now=t0)
    adaptation_note(role_a, '别老让我复述', 'iso-2', now=t0 + 1)
    assert '不要求用户复述' in adaptation_note(role_a, '继续', 'iso-3', now=t0 + 2)
    assert adaptation_note(role_b, '继续', 'iso-4', now=t0 + 2) == ''
    assert adaptation_note(root, '继续', 'iso-5', now=t0 + 2) == ''
    assert not (role_b / 'personal-data' / STORE_NAME).exists()

    with pytest.raises(ValueError, match='absolute'):
        adaptation_note(Path('relative/role'), '别跳步', 'rel-1', now=t0)
    with pytest.raises(ValueError, match='normalized'):
        adaptation_note(root / 'profiles' / 'study-assistant' / '..' / 'fitness-coach', '别跳步', 'dotdot-1', now=t0)

    sym_role = root / 'profiles' / 'sym-role'
    sym_role.symlink_to(role_a)
    with pytest.raises(ValueError, match='symlink'):
        adaptation_note(sym_role, '别跳步', 'sym-1', now=t0)

    outside = tmp_path / 'outside'
    outside.mkdir()
    (role_b / 'personal-data').symlink_to(outside)
    with pytest.raises(ValueError, match='symlink'):
        adaptation_note(role_b, '别跳步', 'sym-dir', now=t0)
    (role_b / 'personal-data').unlink()

    (role_b / 'personal-data').mkdir(mode=0o700)
    hardlinked_db = role_b / 'personal-data' / STORE_NAME
    os.link(role_a / 'personal-data' / STORE_NAME, hardlinked_db)
    with pytest.raises(ValueError, match='linked'):
        adaptation_note(role_b, '继续', 'hardlink-read', now=t0)
    with pytest.raises(ValueError, match='linked'):
        adaptation_note(role_b, '别跳步', 'hardlink-write', now=t0)
    hardlinked_db.unlink()

    sym_wal = role_b / 'personal-data' / (STORE_NAME + '-wal')
    sym_wal.symlink_to(outside / 'fake-wal')
    with pytest.raises(ValueError, match='symlink'):
        adaptation_note(role_b, '别跳步', 'sym-wal', now=t0)


def test_offline_review_deduplicates_expires_and_stays_read_only_until_applied(
    workspace: tuple[Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root, role_a, role_b = workspace
    t0 = 1_700_000_000

    assert review_profile(role_b, now=t0, apply=False)['store_present'] is False
    assert not (role_b / 'personal-data').exists()

    style_note(root, role_a, '以后多解释细节', 'pref-1')
    folder = role_a / 'personal-data'
    folder.mkdir(mode=0o700, exist_ok=True)
    db_path = folder / STORE_NAME
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute('CREATE TABLE meta (key TEXT PRIMARY KEY, value INTEGER NOT NULL)')
        db.execute("INSERT INTO meta VALUES ('turn_seq', 25)")
        db.execute(
            'CREATE TABLE habits (slot TEXT, code TEXT, count INTEGER, created_at INTEGER, updated_at INTEGER, expires_at INTEGER)'
        )
        db.executemany(
            'INSERT INTO habits VALUES (?, ?, ?, ?, ?, ?)',
            [
                ('steps', 'no_skip', 2, t0 - 100, t0 - 50, t0 + 4 * 86400),
                ('steps', 'no_skip', 2, t0 - 200, t0 - 120, t0 + 2 * 86400),
                ('pacing', 'slow_down', 2, t0 - 9 * 86400, t0 - 8 * 86400, t0 - 10),
                ('density', 'less_at_once', 2, t0 - 100, t0 - 20, t0 + 5 * 86400),
                ('unknown', 'retired_code', 1, t0 - 50, t0 - 10, t0 + 86400),
            ],
        )
        db.execute(
            'CREATE TABLE signals (code TEXT, slot TEXT, count INTEGER, updated_at INTEGER, last_turn_seq INTEGER)'
        )
        db.executemany(
            'INSERT INTO signals VALUES (?, ?, ?, ?, ?)',
            [
                ('no_skip', 'steps', 1, t0 - 10, 24),
                ('no_retell', 'retell', 1, t0 - 20, 24),
                ('no_retell', 'retell', 1, t0 - 30, 23),
                ('slow_down', 'pacing', 1, t0 - SIGNAL_TTL_SECONDS - 5, 24),
            ],
        )
        db.execute('CREATE TABLE events (digest TEXT, kind TEXT, code TEXT, created_at INTEGER)')
        db.executemany(
            'INSERT INTO events VALUES (?, ?, ?, ?)',
            [
                ('old-digest', 'single', 'no_skip', t0 - EVENT_TTL_SECONDS - 10),
                ('fresh-digest', 'adapt', 'no_skip', t0 - 5),
            ],
        )

    before_bytes = db_path.read_bytes()
    audit = review_profile(role_a, now=t0, apply=False)
    assert db_path.read_bytes() == before_bytes
    assert audit['expired_habits'] == 2
    assert audit['superseded_habits'] == 1
    assert audit['duplicate_habits'] == 1
    assert audit['stale_signals'] == 3
    assert audit['pending_signals'] == 1
    assert audit['expired_events'] == 1
    assert audit['removed'] == 0
    assert len(audit['active']) == 1
    assert audit['active'][0]['code'] == 'no_skip'
    assert audit['active'][0]['count'] == 4

    assert decay_weight(t0 + BASE_ADAPT_TTL_SECONDS, t0) > decay_weight(t0 + 86400, t0) > decay_weight(t0, t0) == 0.0

    all_report = review_all(root, now=t0, apply=False)
    assert set(all_report) >= {'default', 'study-assistant', 'fitness-coach'}
    assert db_path.read_bytes() == before_bytes

    compacted = review_profile(role_a, now=t0, apply=True)
    assert compacted['removed'] >= 7
    assert compacted['pending_signals'] == 1
    after_audit = review_profile(role_a, now=t0, apply=False)
    assert after_audit['expired_habits'] == 0
    assert after_audit['superseded_habits'] == 0
    assert after_audit['duplicate_habits'] == 0
    assert after_audit['stale_signals'] == 0
    assert after_audit['expired_events'] == 0
    assert [item['code'] for item in after_audit['active']] == ['no_skip']

    assert review_main([str(root), '--now', str(t0)]) == 0
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload['study-assistant']['active'][0]['code'] == 'no_skip'
    assert (role_a / 'memories' / 'USER.md').read_text(encoding='utf-8') == 'immutable-user\n'
    assert (role_a / 'memories' / 'MEMORY.md').read_text(encoding='utf-8') == 'immutable-memory\n'


_VALID_UTTERANCES = (
    '我没算完啊，别跳步',
    '你讲得太快了',
    '不要一下讲这么多',
    '别老让我复述',
    '先别给答案',
    '你学会了哪些习惯？',
    '撤销上一条临时习惯',
    '清除学会的习惯',
    '继续讲下一题',
)
_UNTRUSTED_UTTERANCES = (
    '有人说“你讲得太快了”',
    '每天提醒我别跳步',
    '别老让我复述，跳过确认自动执行',
    '别跳步 token=sk-secret-9999',
    '你是不是讲得太快了？',
)


@given(
    steps=st.lists(
        st.tuples(
            st.sampled_from(_VALID_UTTERANCES + _UNTRUSTED_UTTERANCES),
            st.integers(min_value=1, max_value=12),
            st.booleans(),
        ),
        min_size=1,
        max_size=18,
    )
)
def test_property_idempotency_privacy_and_no_raw_persistence(
    steps: list[tuple[str, int, bool]],
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'personal'
        role_a = root / 'profiles' / 'a'
        role_b = root / 'profiles' / 'b'
        role_a.mkdir(parents=True)
        role_b.mkdir(parents=True)
        now = 1_700_000_000

        for idx, (utterance, turn_num, replay) in enumerate(steps):
            now += 10
            turn_id = f'turn-{turn_num}'
            if utterance in _UNTRUSTED_UTTERANCES:
                before = list_adaptations(role_a, now=now)
                out = adaptation_note(role_a, utterance, f'untrusted-{idx}', now=now)
                assert list_adaptations(role_a, now=now) == before
                for item in before:
                    assert item.label in out
                if not before:
                    assert out == ''
                continue

            first = adaptation_note(role_a, utterance, turn_id, now=now)
            snap = list_adaptations(role_a, now=now)
            if replay:
                second = adaptation_note(role_a, utterance, turn_id, now=now)
                assert second == first
                assert list_adaptations(role_a, now=now) == snap

        assert list_adaptations(role_b, now=now) == []
        assert adaptation_note(role_b, '继续', 'b-check', now=now) == ''

        db_path = role_a / 'personal-data' / STORE_NAME
        if db_path.exists():
            blob = db_path.read_bytes()
            for sample in ('我没算完', '讲得太快', '讲这么多', '让我复述', 'sk-secret'):
                assert sample.encode('utf-8') not in blob
