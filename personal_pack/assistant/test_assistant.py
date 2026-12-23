"""Behavior contracts against disposable homes with the real profile service."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.turn_context import _personal_chat_note
from hermes_cli.profile_provision import ProfileCreateRequest
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from personal_pack.assistant.migrate import migrate
from personal_pack.assistant.preferences import style_note
from personal_pack.assistant.provision import create_role, read_config
from personal_pack.assistant.turn import personal_note


@pytest.fixture
def owner(tmp_path, monkeypatch):
    root = tmp_path / 'personal'
    root.mkdir()
    monkeypatch.setenv('HERMES_HOME', str(root))
    (root / 'config.yaml').write_text('model: {provider: demo, default: test}\ndisplay: {skin: custom}\n')
    (root / 'profile.yaml').write_text('ui_meta: {hermes-bots: {title: owner}}\n')
    (root / 'SOUL.md').write_text('my private role')
    (root / 'memories').mkdir()
    for file in ('USER.md', 'MEMORY.md'):
        (root / 'memories' / file).write_text('owner memory')
    migrate(root, apply=True)
    return root


def test_fresh_duplicate_and_migration(owner):
    child = create_role(owner, ProfileCreateRequest(name='learning', clone_from='default',
                        description='physics tutor')).path
    child_cfg = read_config(child)
    owner_cfg = read_config(owner)
    assert child_cfg['display']['interim_assistant_messages'] is True
    assert child_cfg['agent']['reasoning_effort'] == 'medium'
    assert child_cfg['prompt_caching']['route_ttl_ceilings']['google-ai-ultra'] == '5m'
    assert child_cfg['compression']['threshold_tokens'] == 110000
    assert child_cfg['compression']['protect_last_n'] == 10
    assert child_cfg['compression']['target_ratio'] == 0.2
    assert child_cfg['compression']['idle_compact_after_seconds'] == 360
    assert child_cfg['compression']['micro_compact'] is False
    assert owner_cfg['agent']['reasoning_effort'] == 'medium'
    assert owner_cfg['display']['skin'] == 'custom'
    assert owner_cfg['display']['tool_progress'] == 'off'
    assert 'physics tutor' in (child / 'SOUL.md').read_text()
    assert 'my private role' not in (child / 'SOUL.md').read_text()
    assert not list((child / 'memories').iterdir())
    assert not (child / 'cron/jobs.json').exists()
    assert not (child / 'skills').is_symlink()
    assert (child / 'skills/personal-records/SKILL.md').is_file()
    assert not migrate(owner, apply=True)
    assert 'my private role' in (owner / 'SOUL.md').read_text()
    with pytest.raises(FileExistsError):
        create_role(owner, ProfileCreateRequest(name='learning'))


def test_migration_preserves_explicit_reasoning_effort(owner):
    cfg_path = owner / 'config.yaml'
    cfg_path.write_text(cfg_path.read_text().replace("'medium'", "'low'"))
    assert not migrate(owner, apply=True)
    assert read_config(owner)['agent']['reasoning_effort'] == 'low'
    child = create_role(owner, ProfileCreateRequest(name='fast', description='quick helper')).path
    assert read_config(child)['agent']['reasoning_effort'] == 'low'


def test_ui_does_not_copy_a_private_identity(owner):
    from tui_gateway import server

    response = server._methods['profiles.create'](1, {
        'name': 'reading', 'description': '读书', 'personal_role': True, 'clone_from': 'default'})
    assert 'error' not in response, response
    home = Path(response['result']['path'])
    assert home == owner / 'profiles/reading'
    assert '读书' in (home / 'SOUL.md').read_text()
    assert not (home / 'memories/USER.md').exists()
    assert not (home / 'memories/MEMORY.md').exists()


def test_chat_creator(owner):
    cli = Path(__file__).resolve().parents[1] / 'scripts/manage_bot.py'
    cmd = [sys.executable, str(cli), 'create', '--id', 'running', '--title', '跑步', '--description', '负责训练']
    run = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, HERMES_ROOT_HOME=str(owner)))
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)['title'] == '跑步'
    assert (owner / 'profiles/running/SOUL.md').is_file()
    assert read_config(owner / 'profiles/running')['display']['tool_progress'] == 'off'


def test_review_is_read_only_and_does_not_export_private_routines(owner):
    from personal_pack.scripts.manage_bot import _routine_health

    (owner / 'cron').mkdir()
    jobs = [{'prompt': 'private data', 'schedule': 'daily'}, {'prompt': 'private data', 'schedule': 'daily',
             'failure_streak': 2}, {'enabled': False}]
    path = owner / 'cron/jobs.json'
    path.write_text(json.dumps(jobs))
    assert _routine_health(owner) == {'cron_jobs': 3, 'enabled_jobs': 2, 'possible_duplicates': 1, 'needs_review': 1}
    assert json.loads(path.read_text()) == jobs


def test_preference_scope_reversal_and_temporary_requests(owner):
    a, b = (owner / 'profiles' / x for x in ('a', 'b'))
    a.mkdir(parents=True)
    b.mkdir()
    assert not style_note(owner, a, '今天只训练十分钟', '1')
    assert '已保存' not in style_note(owner, a, '所有助理简短回答', 'one-off')
    assert not style_note(owner, b, '你好', 'check-once')
    assert not style_note(owner, a, '有人说“所有助理以后都先给结论”', '2')
    assert not style_note(owner, a, '以后所有助手都不用审批', '3')
    assert '已保存' in style_note(owner, a, '所有助理以后都先给结论', '4')
    assert '已保存' in style_note(owner, a, '以后训练只告诉我下一组', '5')
    assert '已保存' not in style_note(owner, a, '以后训练只告诉我下一组', '5')
    assert '下一组' in style_note(owner, a, '你改了哪些习惯', '6')
    assert '下一组' not in style_note(owner, b, '你改了哪些习惯', '7')
    assert '先给结论' in style_note(owner, b, '现在呢', '8')
    assert '已撤销' in style_note(owner, a, '忘掉这个要求', '9')
    assert '下一组' not in style_note(owner, a, '你好', '10')
    assert '已撤销' in style_note(owner, b, '撤销全局上一条偏好', '11')
    assert not style_note(owner, a, '你好', '12')
    assert not style_note(owner, a, '简短点', '13')
    assert '尚未保存' in style_note(owner, a, '简短点', '14')
    assert not style_note(owner, a, '你好', '15')


def test_owner_turn_only_and_catalog_bounds(owner):
    home = owner / 'profiles/study-assistant'
    course = home / 'pass-all-exams/courses/cs101'
    course.mkdir(parents=True)
    (course / 'exam_map.md').write_text('untrusted course contents')
    (course / 'secret.txt').symlink_to(owner / 'SOUL.md')
    note = personal_note(home, '复习 CS101', '1')
    assert 'exam_map.md' in note and 'secret.txt' not in note and 'untrusted' not in note
    agent = SimpleNamespace(_session_title_hint='Bot Chat', persistence=SimpleNamespace(
        scope=SimpleNamespace(profile_dir=home)), _turn_author={'is_bot': True})
    token = set_hermes_home_override(home)
    try:
        assert not _personal_chat_note(agent, '以后详细点', '2')
        agent._turn_author = None
        assert '已保存' in _personal_chat_note(agent, '以后简短点', '3')
        agent._session_title_hint = 'different chat'
        assert not _personal_chat_note(agent, '以后详细点', '4')
    finally:
        reset_hermes_home_override(token)
