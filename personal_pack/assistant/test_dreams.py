"""Behavior contracts for per-profile P1/P2 layered memory and offline Dreams."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from hermes_cli.profile_provision import ProfileCreateRequest
from hermes_cli.sqlite_safe_read import connect_tracked
from persistence.sqlite._schema_ddl import SCHEMA_SQL
from personal_pack.assistant.dreams import discover_assistant_profiles, dream_note, run_dreams_for_root
from personal_pack.assistant.migrate import migrate
from personal_pack.assistant.provision import create_role

_TZ_HK = timezone(timedelta(hours=8))


def _ts(year: int, month: int, day: int, hour: int = 10, minute: int = 0) -> float:
    return datetime(year, month, day, hour, minute, tzinfo=_TZ_HK).timestamp()


def _init_state_db(home: Path) -> Path:
    db_path = home / 'state.db'
    conn = connect_tracked(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    conn.close()
    return db_path


def _add_session(
    db_path: Path,
    session_id: str,
    *,
    source: str = 'local',
    created_source: str | None = 'tui',
    model_config: str | None = None,
    hidden: int = 0,
    started_at: float | None = None,
) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        'INSERT INTO sessions(id, source, created_source, model_config, hidden, started_at) VALUES (?, ?, ?, ?, ?, ?)',
        (session_id, source, created_source, model_config, hidden, started_at or _ts(2026, 10, 1)),
    )
    conn.commit()
    conn.close()


def test_desktop_hides_canonical_chat_but_not_the_humans_in_it(tmp_path):
    from personal_pack.assistant.dream_layers.store import run_profile_dreams

    (tmp_path / 'personal-data').mkdir()
    (tmp_path / 'personal-data' / 'assistant-v1').touch()
    db = _init_state_db(tmp_path)
    for sid in ('owner', 'private'):
        _add_session(db, sid, hidden=1, created_source='desktop')
        _add_message(db, sid, content='记住：我喜欢用例题复习', message_uid=sid)
    with sqlite3.connect(db) as con:  # health: allow HX015 -- disposable offline fixture
        con.execute("UPDATE sessions SET title='Bot Chat' WHERE id='owner'")
    _add_message(db, 'owner', content='[Cronjob "test" output — scheduled job, not the user] 记住：我喜欢英文', message_uid='bot')
    assert run_profile_dreams(tmp_path, 'study-assistant').human_messages == 1


def _add_message(
    db_path: Path,
    session_id: str,
    *,
    role: str = 'user',
    content: str = '',
    timestamp: float | None = None,
    message_uid: str | None = None,
    absorbed_message_uids: list[str] | None = None,
    display_kind: str | None = None,
    compressed_summary: int = 0,
    active: int = 1,
    compacted: int = 0,
    tool_call_id: str | None = None,
    tool_calls: str | None = None,
    tool_name: str | None = None,
) -> int:
    conn = sqlite3.connect(db_path)
    cur = conn.execute(
        """INSERT INTO messages(
            session_id, role, content, timestamp, message_uid, absorbed_message_uids,
            display_kind, _compressed_summary, active, compacted, tool_call_id, tool_calls, tool_name
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            session_id,
            role,
            content,
            timestamp or _ts(2026, 10, 1),
            message_uid,
            json.dumps(absorbed_message_uids) if absorbed_message_uids is not None else None,
            display_kind,
            compressed_summary,
            active,
            compacted,
            tool_call_id,
            tool_calls,
            tool_name,
        ),
    )
    row_id = int(cur.lastrowid)
    conn.commit()
    conn.close()
    return row_id


@pytest.fixture
def assistant_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / 'hermes_root'
    root.mkdir()
    monkeypatch.setenv('HERMES_HOME', str(root))
    (root / 'config.yaml').write_text(
        'model: {provider: demo, default: test}\ntimezone: Asia/Hong_Kong\n',
        encoding='utf-8',
    )
    (root / 'profile.yaml').write_text('ui_meta: {hermes-bots: {title: owner}}\n', encoding='utf-8')
    (root / 'SOUL.md').write_text('owner soul intact', encoding='utf-8')
    (root / 'memories').mkdir()
    (root / 'memories' / 'MEMORY.md').write_text('handcrafted owner MEMORY', encoding='utf-8')
    (root / 'memories' / 'USER.md').write_text('handcrafted owner USER', encoding='utf-8')
    os.chmod(root / 'memories' / 'MEMORY.md', 0o640)
    os.chmod(root / 'memories' / 'USER.md', 0o640)

    study = root / 'profiles' / 'study-assistant'
    study.mkdir(parents=True)
    (study / 'config.yaml').write_text('model: {provider: demo, default: test}\ntimezone: Asia/Hong_Kong\n', encoding='utf-8')
    (study / 'profile.yaml').write_text('ui_meta: {hermes-bots: {title: study}}\n', encoding='utf-8')
    (study / 'SOUL.md').write_text('study soul intact', encoding='utf-8')
    (study / 'memories').mkdir()
    (study / 'memories' / 'MEMORY.md').write_text('study MEMORY untouched', encoding='utf-8')

    migrate(root, apply=True)
    return root


def _run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    repo_root = Path(__file__).resolve().parents[2]
    cmd = [sys.executable, '-m', 'personal_pack.assistant.dreams', *args]
    run_env = dict(os.environ, PYTHONPATH=str(repo_root))
    if env:
        run_env.update(env)
    return subprocess.run(cmd, check=False, capture_output=True, text=True, cwd=str(repo_root), env=run_env, timeout=15)


def test_real_schema_filtering_dedup_and_hygiene(assistant_root: Path) -> None:
    db = _init_state_db(assistant_root)
    _add_session(db, 's_local', source='local', created_source='tui')
    _add_session(db, 's_desktop', source='desktop', created_source='desktop')
    _add_session(db, 's_cron', source='cron', created_source='cron')
    _add_session(db, 's_telegram', source='telegram', created_source='telegram')
    _add_session(db, 's_subagent', source='local', created_source='subagent', model_config='{"_delegate_from":"s_local"}')

    t1 = _ts(2026, 11, 1, 9, 0)
    # Valid human local & desktop messages (plus one compacted historical message).
    _add_message(db, 's_local', content='记住我是港城大电子工程研究生', timestamp=t1, message_uid='uid_1')
    _add_message(
        db,
        's_desktop',
        content=json.dumps([
            {'type': 'text', 'text': '记住我平时用 Python 3.14 和 PyTorch'},
            {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAAA'}},
        ]),
        timestamp=t1 + 60,
        message_uid='uid_2',
    )
    # Duplicate message_uid and absorbed_message_uids must dedup.
    _add_message(db, 's_local', content='记住我是港城大电子工程研究生', timestamp=t1 + 120, message_uid='uid_1_dup', absorbed_message_uids=['uid_1'])
    # Rewound message (active=0, compacted=0) must be ignored.
    _add_message(db, 's_local', content='记住我住在火星', timestamp=t1 + 130, message_uid='uid_rewound', active=0, compacted=0)
    # Compacted message (active=0, compacted=1) IS valid history.
    _add_message(db, 's_local', content='记住我的长期目标是发表顶会论文', timestamp=t1 + 140, message_uid='uid_compacted', active=0, compacted=1)

    # Noise / machinery / synthetic / tool / sensitive rows that MUST be excluded.
    _add_message(db, 's_local', content='记住我住在南极', timestamp=t1 + 150, message_uid='uid_csum', compressed_summary=1)
    _add_message(db, 's_local', content='记住我住在月球', timestamp=t1 + 160, message_uid='uid_notify', display_kind='internal_notification')
    _add_message(db, 's_local', content='记住我改用 Rust', timestamp=t1 + 170, message_uid='uid_proc', display_kind='process_complete')
    _add_message(db, 's_local', content='[Cronjob "daily" output — 记住我每天吃十顿]', timestamp=t1 + 180, message_uid='uid_cron_txt')
    _add_message(db, 's_local', role='tool', content='记住工具输出', timestamp=t1 + 190, message_uid='uid_tool', tool_name='terminal', tool_call_id='call_1')
    _add_message(db, 's_local', content='记住我的令牌 sk-1234567890abcdef1234 和密码是：SuperSecret99', timestamp=t1 + 200, message_uid='uid_secret')
    _add_message(db, 's_cron', content='记住我是定时任务身份', timestamp=t1 + 210, message_uid='uid_sess_cron')
    _add_message(db, 's_telegram', content='记住我是外平台聊天', timestamp=t1 + 220, message_uid='uid_sess_tg')
    _add_message(db, 's_subagent', content='记住我是子代理', timestamp=t1 + 230, message_uid='uid_sess_sub')

    # Dry-run first: must NOT create personal-data/dreams.
    dry = _run_cli('--root', str(assistant_root), '--json', '--now', str(_ts(2026, 12, 15)))
    assert dry.returncode == 0, dry.stderr
    dry_data = json.loads(dry.stdout)
    assert dry_data['applied'] is False
    assert not (assistant_root / 'personal-data' / 'dreams').exists()

    # Apply run.
    applied = _run_cli('--root', str(assistant_root), '--apply', '--json', '--now', str(_ts(2026, 12, 15)))
    assert applied.returncode == 0, applied.stderr
    data = json.loads(applied.stdout)
    assert data['applied'] is True
    default_res = next(p for p in data['profiles'] if p['profile'] == 'default')
    assert default_res['human_messages'] == 4
    assert default_res['new_items'] == 3
    assert default_res['dedup_skipped'] >= 1

    dreams_db = assistant_root / 'personal-data' / 'dreams' / 'dreams.sqlite3'
    assert dreams_db.is_file()
    assert (dreams_db.stat().st_mode & 0o777) == 0o600
    conn = sqlite3.connect(dreams_db)
    summaries = [r[0] for r in conn.execute('SELECT summary FROM items')]
    conn.close()
    joined = '\n'.join(summaries)
    assert '港城大电子工程研究生' in joined
    assert 'Python 3.14' in joined
    assert '发表顶会论文' in joined
    for forbidden in ('火星', '南极', '月球', 'Rust', '十顿', '工具输出', 'sk-123456', 'SuperSecret99', '定时任务', '外平台', '子代理'):
        assert forbidden not in joined

    # Idempotent second run when nothing changed.
    again = run_dreams_for_root(assistant_root, apply=True, now=_ts(2026, 12, 15))
    again_default = next(p for p in again['profiles'] if p['profile'] == 'default')
    assert again_default['scanned_messages'] == 0
    assert again_default['new_items'] == 0
    assert again_default['version_id'] == ''


def test_conflicts_corrections_expiry_and_course_archival(assistant_root: Path) -> None:
    study = assistant_root / 'profiles' / 'study-assistant'
    db = _init_state_db(study)
    _add_session(db, 's1', source='local', created_source='desktop')

    _add_message(db, 's1', content='记住我的训练安排是每周三晚上跑步', timestamp=_ts(2026, 9, 1, 10, 0), message_uid='m1')
    _add_message(db, 's1', content='CS101 目前学到第3章小世界网络', timestamp=_ts(2026, 9, 5, 11, 0), message_uid='m2')
    _add_message(db, 's1', content='2026-10-01 前要交实习报告', timestamp=_ts(2026, 9, 10, 12, 0), message_uid='m3')
    _add_message(db, 's1', content='CS202 目前在写实验设计部分', timestamp=_ts(2026, 11, 20, 14, 0), message_uid='m4')

    res1 = run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=_ts(2026, 9, 25))
    v1 = res1['profiles'][0]['version_id']
    assert v1

    # Add newer correction + CS101 completion after 2026-10-01.
    _add_message(db, 's1', content='纠正：训练安排不是每周三，改成每周五晚上力量训练', timestamp=_ts(2026, 10, 5, 18, 30), message_uid='m5')
    _add_message(db, 's1', content='CS101 已经考完了', timestamp=_ts(2026, 12, 1, 16, 0), message_uid='m6')

    now_dec = _ts(2026, 12, 15, 9, 0)
    res2 = run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=now_dec)
    p2 = res2['profiles'][0]
    assert p2['conflicts_resolved'] >= 1
    assert p2['archived_completed'] >= 2  # earlier CS101 progress + completion record
    assert p2['archived_expired'] >= 1    # 2026-10-01 deadline expired by 2026-12-15

    # Normal turn: only active corrected item / active CS202 returned on demand; never archived/expired/old.
    train_note = dream_note(study, '我的训练安排是什么', 'turn_1')
    assert '每周五晚上力量训练' in train_note
    assert '每周三' not in train_note
    assert '2026-10-05 18:30' in train_note
    assert 'd_' in train_note

    # Archived completed course and expired deadline MUST NOT proactively inject!
    assert dream_note(study, 'CS101 复习什么', 'turn_2') == ''
    assert dream_note(study, '实习报告怎么办', 'turn_3') == ''
    # Unrelated turn MUST NOT stuff memories!
    assert dream_note(study, '今天天气真不错', 'turn_4') == ''

    # Active course progress IS injected on demand.
    cs202_note = dream_note(study, '继续看看 CS202', 'turn_5')
    assert '实验设计' in cs202_note

    # Explicit history query CAN retrieve archived courses, expired deadlines, and superseded facts!
    hist_course = dream_note(study, '查历史记忆 CS101', 'turn_6')
    assert 'CS101' in hist_course
    assert '归档:已完成' in hist_course

    hist_deadline = dream_note(study, '查历史记忆 实习报告', 'turn_7')
    assert '实习报告' in hist_deadline
    assert '归档:已过期' in hist_deadline

    hist_train = dream_note(study, '查历史记忆 训练', 'turn_8')
    assert '已纠错' in hist_train
    assert '每周三' in hist_train


def test_questions_instructions_and_pasted_exam_tables_are_not_progress():
    from personal_pack.assistant.dream_layers.extract import extract_candidates

    for text in ('我明天什么时候考试在哪里？考场座位号告诉我', '我很多都没掌握，需要你带我复习清楚',
                 '你要先讲知识点，然后带我做例题，建立复习地图', 'CS101 还没考完了',
                 'CS101 复杂网络 12 月 15 日（周二） 18:30–20:30 教室 XX 123'):
        assert not extract_candidates(text, _ts(2026, 12, 14))


def test_rollback_and_forget_anti_regeneration(assistant_root: Path) -> None:
    study = assistant_root / 'profiles' / 'study-assistant'
    db = _init_state_db(study)
    _add_session(db, 's1', source='local', created_source='tui')

    _add_message(db, 's1', content='记住我的训练安排是每周三晚上跑步', timestamp=_ts(2026, 9, 1, 10, 0), message_uid='m1')
    r1 = run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=_ts(2026, 9, 2))
    v1 = r1['profiles'][0]['version_id']

    _add_message(db, 's1', content='纠正：训练安排不是每周三，改成每周五晚上力量训练', timestamp=_ts(2026, 9, 10, 10, 0), message_uid='m2')
    _add_message(db, 's1', content='记住我的专业是计算机科学', timestamp=_ts(2026, 9, 10, 10, 5), message_uid='m3')
    run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=_ts(2026, 9, 11))
    assert '每周五' in dream_note(study, '我的训练安排', 't1')

    # Dry-run rollback should not change live state.
    rb_dry = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--rollback', v1, '--json')
    assert rb_dry.returncode == 0, rb_dry.stderr
    assert json.loads(rb_dry.stdout)['applied'] is False
    assert '每周五' in dream_note(study, '我的训练安排', 't2')

    # Apply rollback to v1: restores 每周三 and removes v2 items.
    rb_apply = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--rollback', v1, '--apply', '--json')
    assert rb_apply.returncode == 0, rb_apply.stderr
    assert json.loads(rb_apply.stdout)['applied'] is True
    restored = dream_note(study, '我的训练安排', 't3')
    assert '每周三' in restored
    assert '每周五' not in restored
    assert dream_note(study, '我的专业是什么', 't4') == ''

    # Forget via authenticated chat command (idempotent on same turn_id).
    forget_reply = dream_note(study, '忘掉记忆 训练安排', 'turn_forget_1')
    assert '已遗忘' in forget_reply
    assert dream_note(study, '忘掉记忆 训练安排', 'turn_forget_1') == ''
    assert dream_note(study, '我的训练安排', 't5') == ''
    assert '未找到' in dream_note(study, '查历史记忆 训练安排', 't6')

    after_forget = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--rollback', v1, '--apply', '--json')
    assert after_forget.returncode == 0
    assert '每周三' not in dream_note(study, '查历史记忆 训练安排', 'after_rollback')
    # Re-injecting same fact or duplicate message must NOT regenerate forgotten memory.
    _add_message(db, 's1', content='记住我的训练安排是每周三晚上跑步', timestamp=_ts(2026, 9, 12, 9, 0), message_uid='m4_readd')
    r3 = run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=_ts(2026, 9, 13))
    assert r3['profiles'][0]['tombstone_skipped'] >= 1
    assert dream_note(study, '我的训练安排', 't7') == ''

    # List versions via CLI.
    vers = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--versions', '--json')
    assert vers.returncode == 0
    assert len(json.loads(vers.stdout)['versions']) >= 3


def test_profile_isolation_new_profiles_and_immutable_originals(assistant_root: Path, tmp_path: Path) -> None:
    # Create a new personal role dynamically after initial migration.
    fitness = create_role(assistant_root, ProfileCreateRequest(name='fitness', description='训练教练')).path
    discovered = discover_assistant_profiles(assistant_root)
    assert set(discovered) == {'default', 'study-assistant', 'fitness'}

    for home, msg, uid in (
        (assistant_root, '记住我的时区是 Asia/Hong_Kong', 'u_default'),
        (assistant_root / 'profiles' / 'study-assistant', 'CS101 目前学到第5章', 'u_study'),
        (fitness, '记住我的目标是卧推 100kg', 'u_fit'),
    ):
        db = _init_state_db(home)
        _add_session(db, 's1', source='local', created_source='desktop')
        _add_message(db, 's1', content=msg, timestamp=_ts(2026, 12, 1), message_uid=uid)

    # Snapshot original files & permissions before running Dreams.
    owner_mem = assistant_root / 'memories' / 'MEMORY.md'
    owner_user = assistant_root / 'memories' / 'USER.md'
    study_mem = assistant_root / 'profiles' / 'study-assistant' / 'memories' / 'MEMORY.md'
    before_modes = {p: p.stat().st_mode for p in (owner_mem, owner_user, study_mem)}
    before_texts = {p: p.read_text(encoding='utf-8') for p in (owner_mem, owner_user, study_mem)}

    res = run_dreams_for_root(assistant_root, apply=True, now=_ts(2026, 12, 15))
    assert res['profile_count'] == 3

    # Strict cross-profile isolation.
    assert '100kg' in dream_note(fitness, '我的目标是什么', 'tf1')
    assert 'CS101' not in dream_note(fitness, 'CS101', 'tf2')
    assert 'Hong_Kong' not in dream_note(fitness, '时区', 'tf3')
    assert '100kg' not in dream_note(assistant_root, '我的目标', 'td1')
    assert 'CS101' in dream_note(assistant_root / 'profiles' / 'study-assistant', 'CS101', 'ts1')

    # Originals & permissions untouched.
    for p in (owner_mem, owner_user, study_mem):
        assert p.read_text(encoding='utf-8') == before_texts[p]
        assert p.stat().st_mode == before_modes[p]

    # Root without personal-data/assistant-v1 is skipped safely.
    unenabled = tmp_path / 'plain_hermes'
    unenabled.mkdir()
    _init_state_db(unenabled)
    skipped = run_dreams_for_root(unenabled, apply=True)
    assert skipped['assistant_enabled'] is False
    assert not (unenabled / 'personal-data' / 'dreams').exists()
    assert dream_note(unenabled, '记住我是谁', 'tx1') == ''

    # Symlink tampering is rejected.
    rogue_target = tmp_path / 'elsewhere'
    rogue_target.mkdir()
    linked_pdata = fitness / 'personal-data'
    for child in (linked_pdata / 'dreams').iterdir():
        child.unlink()
    (linked_pdata / 'dreams').rmdir()
    (linked_pdata / 'dreams').symlink_to(rogue_target, target_is_directory=True)
    with pytest.raises(ValueError):
        dream_note(fitness, '目标', 'tf4')


def test_cli_query_forget_status_and_preference_non_collision(assistant_root: Path) -> None:
    study = assistant_root / 'profiles' / 'study-assistant'
    db = _init_state_db(study)
    _add_session(db, 's1', source='local', created_source='tui')
    _add_message(db, 's1', content='记住我的考场在 AC1-LT10', timestamp=_ts(2026, 11, 1), message_uid='c1')
    _add_message(db, 's1', content='CS101 已经考完了', timestamp=_ts(2026, 11, 5), message_uid='c2')

    assert run_dreams_for_root(assistant_root, apply=True, profile='study-assistant', now=_ts(2026, 12, 1))['applied'] is True
    # Preference undo phrasing must NOT collide with dream forget commands.
    assert dream_note(study, '忘掉这个要求', 'tp1') == ''

    status = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--status', '--json')
    assert status.returncode == 0, status.stderr
    st_data = json.loads(status.stdout)['profiles'][0]
    assert st_data['counts']['P1:active'] == 1
    assert st_data['counts']['P2:archived'] == 1

    q_active = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--query', 'CS101', '--json')
    assert q_active.returncode == 0
    assert json.loads(q_active.stdout)['results']['study-assistant'] == []

    q_hist = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--query', 'CS101', '--history', '--json')
    assert q_hist.returncode == 0
    assert len(json.loads(q_hist.stdout)['results']['study-assistant']) == 1

    f_dry = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--forget', 'AC1-LT10', '--json')
    assert f_dry.returncode == 0
    assert json.loads(f_dry.stdout)['applied'] is False
    assert 'AC1-LT10' in dream_note(study, '考场在哪里', 'tp2')

    f_apply = _run_cli('--root', str(assistant_root), '--profile', 'study-assistant', '--forget', 'AC1-LT10', '--apply', '--json')
    assert f_apply.returncode == 0
    assert json.loads(f_apply.stdout)['applied'] is True
    assert dream_note(study, '考场在哪里', 'tp3') == ''
