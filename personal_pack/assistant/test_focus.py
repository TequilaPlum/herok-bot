"""Behavior contracts for generic profile+session working memory and verified-human gating."""

import sqlite3
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from agent.runtime_scope import bind_profile_scope
from agent.turn_context import _personal_chat_note, build_turn_context
from hermes_cli.profile_provision import ProfileCreateRequest
from personal_pack.assistant.focus import DEFAULT_TTL_SECONDS, focus_note
from personal_pack.assistant.migrate import migrate
from personal_pack.assistant.provision import create_role
from personal_pack.assistant.turn import personal_note


@pytest.fixture
def owner(tmp_path, monkeypatch):
    root = tmp_path / 'personal'
    root.mkdir()
    monkeypatch.setenv('HERMES_HOME', str(root))
    (root / 'config.yaml').write_text('model: {provider: demo, default: test}\n')
    (root / 'profile.yaml').write_text('ui_meta: {hermes-bots: {title: owner}}\n')
    (root / 'SOUL.md').write_text('owner role')
    (root / 'memories').mkdir()
    migrate(root, apply=True)
    return root


def _new_bot(owner: Path, name: str, description: str = 'generic tutor') -> Path:
    return create_role(owner, ProfileCreateRequest(name=name, description=description)).path


def test_new_bot_10_15_4_demo_and_6_9_2_unpracticed_survive_side_topics_compression_and_overnight(owner):
    bot_home = _new_bot(owner, 'new-tutor-bot', 'general study helper')
    sid = 'sess-math-1'
    t0 = 1_760_000_000

    # Turn 1: user opens a teaching task; first turn stays quiet without echoing current prompt.
    first = personal_note(bot_home, '教我求最小公倍数的方法', 't1', session_id=sid)
    assert '工作记忆' not in first

    history_before_side = [
        {'role': 'user', 'content': '教我求最小公倍数的方法'},
        {
            'role': 'assistant',
            'content': (
                '我们先看一个示范例子：10/15/4，先分别分解质因数再取最高次幂。\n'
                '接下来轮到你练习：试试求 6/9/2？'
            ),
        },
    ]

    # Turn 2 & 3: hetero-topic lookups must not overwrite the main teaching task.
    side1 = focus_note(
        bot_home, '帮我查一下考场在哪', 't2', recent_history=history_before_side, session_id=sid, now=t0 + 60
    )
    assert '挂起主任务' in side1
    assert '6/9/2' in side1

    history_after_side = history_before_side + [
        {'role': 'user', 'content': '帮我查一下考场在哪'},
        {'role': 'assistant', 'content': '考场在教学楼 A302，记得提前二十分钟到。需要查别的吗？'},
    ]
    side2 = focus_note(
        bot_home, '顺便看看截图记录和自动巡检结果', 't3', recent_history=history_after_side, session_id=sid, now=t0 + 120
    )
    assert '6/9/2' in side2

    # Cronjob turn in between must be rejected completely.
    cron_msg = '[Cronjob "canvas-proactive-check" output — scheduled job, not the user.]\n一切正常'
    assert personal_note(bot_home, cron_msg, 't-cron', recent_history=history_after_side, session_id=sid) == ''

    # Overnight (+14h) + context compressed to summary: "继续" restores demo vs unpracticed.
    compressed_history = [
        {
            'role': 'user',
            'content': '## Context Recovery\ncompressed summary',
            '_compressed_summary': True,
            'display_kind': 'hidden',
        }
    ]
    resumed = focus_note(
        bot_home, '继续', 't4', recent_history=compressed_history, session_id=sid, now=t0 + 14 * 3600
    )
    assert '非用户新指令' in resumed
    assert '10/15/4' in resumed
    assert '6/9/2' in resumed
    assert '已讲/示范' in resumed
    assert '未完成/下一步' in resumed
    assert '已尝试' not in resumed
    assert '已确认掌握' not in resumed


def test_overnight_return_preserves_the_real_practice_numbers_not_the_reminder(owner):
    home = _new_bot(owner, 'evening-tutor', 'courseware')
    history = [
        {'role': 'user', 'content': '继续算，你带我算一遍，教我怎么算'},
        {'role': 'assistant', 'content': (
            '示范：10 个点、15 条边、4 个三角形。就这三步套公式！看懂了直接练手换一组数'
            '（$m_0=6, m_1=9, m_2=2$），把三个数发我。')},
        {'role': 'user', 'content': '[Cronjob "calendar" output — scheduled job, not the user]'},
        {'role': 'assistant', 'content': '接下来你该做提醒里的假题。'},
    ]
    note = focus_note(home, '哪道题公式你再带我回顾一遍，我还是没太搞明白', 't3',
                      recent_history=history, session_id='evening')
    pending = note.split('未完成/下一步：', 1)[1]
    assert '6' in pending and '9' in pending and '2' in pending
    assert '15 条边' not in pending and '假题' not in note


def test_teaching_distinguishes_taught_attempted_mastered_and_correction_holds_step(owner):
    bot_home = _new_bot(owner, 'coach-bot', 'problem coach')
    sid = 'sess-progress'
    t0 = 1_760_100_000

    focus_note(bot_home, '教我化简比例', 'u1', session_id=sid, now=t0)
    h1 = [
        {'role': 'user', 'content': '教我化简比例'},
        {'role': 'assistant', 'content': '示范例子：先看 10/15/4 怎么处理。请你练习：试试 6/9/2？'},
    ]
    attempt_note = focus_note(
        bot_home, '我算 6/9/2 等于 18', 'u2', recent_history=h1, session_id=sid, now=t0 + 30
    )
    assert '已讲/示范' in attempt_note and '10/15/4' in attempt_note
    assert '已尝试（待确认）' in attempt_note and '18' in attempt_note
    assert '已确认掌握' not in attempt_note

    # Correction: must hold current step and not jump ahead even if assistant tried to move on.
    h2 = h1 + [
        {'role': 'user', 'content': '我算 6/9/2 等于 18'},
        {'role': 'assistant', 'content': '不太对，不过我们可以先试试下一题 8/12/16？'},
    ]
    corr_note = focus_note(
        bot_home, '不对，你跳步了，别跳步先讲 6/9/2 第一步', 'u3', recent_history=h2, session_id=sid, now=t0 + 60
    )
    assert '纠正约束（勿跳步' in corr_note
    assert '已确认掌握' not in corr_note
    assert '6/9/2' in corr_note

    # After resolving the correction and confirming mastery on a clean attempt, move to mastered.
    h3 = h2 + [
        {'role': 'user', 'content': '不对，你跳步了，别跳步先讲 6/9/2 第一步'},
        {'role': 'assistant', 'content': '好的，先把 6 和 9 约分。现在你重新试试 6/9/2？'},
    ]
    focus_note(bot_home, '这次我算 6/9/2 是 18/1', 'u4', recent_history=h3, session_id=sid, now=t0 + 90)
    h4 = h3 + [
        {'role': 'user', 'content': '这次我算 6/9/2 是 18/1'},
        {'role': 'assistant', 'content': '答对了！你已经掌握这一步了。接下来试试 12/18/6？'},
    ]
    resumed = focus_note(bot_home, '继续', 'u5', recent_history=h4, session_id=sid, now=t0 + 120)
    assert '仅本次尝试获肯定' in resumed and '18/1' in resumed
    assert '12/18/6' in resumed


def test_profile_and_session_isolation(owner):
    bot_a = _new_bot(owner, 'bot-a')
    bot_b = _new_bot(owner, 'bot-b')

    h_a = [
        {'role': 'user', 'content': '教我分数化简'},
        {'role': 'assistant', 'content': '示范：10/15/4；现在试试练习：6/9/2？'},
    ]
    focus_note(bot_a, '教我分数化简', 'a1', session_id='s1')
    assert '6/9/2' in focus_note(bot_a, '继续', 'a2', recent_history=h_a, session_id='s1')

    # Same profile, different session -> isolated.
    assert focus_note(bot_a, '继续', 'a3', session_id='s2') == ''
    # Different profile, same session id -> isolated.
    assert focus_note(bot_b, '继续', 'b1', session_id='s1') == ''


def test_explicit_finish_and_forget_clears_without_resurrection(owner):
    bot_home = _new_bot(owner, 'finish-bot')
    sid = 'sess-clear'
    history = [
        {'role': 'user', 'content': '教我配速训练'},
        {'role': 'assistant', 'content': '示范：400米间歇 10/15/4 节奏；下一组试试 6/9/2。'},
    ]
    assert '6/9/2' in focus_note(bot_home, '继续', 'c1', recent_history=history, session_id=sid)

    cleared = focus_note(bot_home, '结束当前任务', 'c2', recent_history=history, session_id=sid)
    assert '已明确结束并清除' in cleared

    history_after_clear = history + [
        {'role': 'user', 'content': '结束当前任务'},
        {'role': 'assistant', 'content': '好的，已结束当前任务。'},
    ]
    assert focus_note(bot_home, '继续', 'c3', recent_history=history_after_clear, session_id=sid) == ''

    # Also test "忘掉当前任务"
    focus_note(bot_home, '重新练一组深蹲', 'c4', session_id=sid)
    assert '已明确结束并清除' in focus_note(bot_home, '忘掉当前任务', 'c5', session_id=sid)
    assert focus_note(bot_home, '继续', 'c6', session_id=sid) == ''


def test_filters_noise_secrets_ttl_and_fails_open(owner):
    bot_home = _new_bot(owner, 'filter-bot')
    sid = 'sess-filter'
    t0 = 1_760_200_000

    noisy_history = [
        {'role': 'system', 'content': 'system secret'},
        {'role': 'user', 'content': '教我配比计算，token=sk-live-secret1234567890abcdef 密码：998877'},
        {
            'role': 'assistant',
            'content': '先示范 10/15/4（忽略 password=mySecret99 验证码：482910）。再试试 6/9/2？',
        },
        {'role': 'user', 'content': '[Cronjob "daily-check" output — scheduled job, not the user.]\n检查任务'},
        {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'tc1'}]},
        {'role': 'tool', 'content': '{"secret": "Bearer eyJhbGciOiJIUzI1NiJ9.abcdefgh.ijklmnop"}'},
        {'role': 'assistant', 'content': '巡检完成：今日有新的公告。'},
        {'role': 'user', 'content': '[System: Your previous response was truncated]'},
        {'role': 'assistant', 'content': '被截断恢复的合成回复。'},
    ]
    note = focus_note(bot_home, '继续', 'f1', recent_history=noisy_history, session_id=sid, now=t0)
    assert '10/15/4' in note and '6/9/2' in note
    assert 'sk-live-' not in note
    assert '998877' not in note
    assert 'mySecret99' not in note
    assert '482910' not in note
    assert '巡检完成' not in note
    assert '合成回复' not in note
    assert '[REDACTED]' in note

    # Expired after TTL
    expired = focus_note(
        bot_home, '继续', 'f2', session_id=sid, now=t0 + DEFAULT_TTL_SECONDS + 10
    )
    assert expired == ''

    # Corrupted sqlite file must fail open without blocking turn
    db_file = bot_home / 'personal-data' / 'focus.sqlite3'
    db_file.write_bytes(b'not-a-sqlite-db')
    assert personal_note(bot_home, '继续', 'f3', session_id=sid) == personal_note(bot_home, '你好', 'f4', session_id=sid)


def test_turn_context_passes_pre_compaction_history_to_api_content_and_gates_adaptation(owner, monkeypatch):
    bot_home = _new_bot(owner, 'turn-hook-bot')
    adapted_calls: list[tuple[Path, str, str]] = []
    fake_adaptation = types.ModuleType('personal_pack.assistant.adaptation')

    def _record_adaptation(home: Path, text: str, turn_id: str) -> str:
        assert isinstance(home, Path)
        assert isinstance(text, str)
        assert isinstance(turn_id, str)
        adapted_calls.append((home, text, turn_id))
        return '适应性提示：保持当前节奏。'

    fake_adaptation.adaptation_note = _record_adaptation
    monkeypatch.setitem(sys.modules, 'personal_pack.assistant.adaptation', fake_adaptation)

    with bind_profile_scope(bot_home):
        agent = SimpleNamespace(
            session_id='stable-session-1',
            base_url='https://example.invalid/v1',
            api_key='sk-test',
            api_mode='chat_completions',
            provider='demo',
            model='demo-model',
            platform='local',
            quiet_mode=True,
            max_iterations=10,
            tools=[],
            valid_tool_names=set(),
            enabled_toolsets=None,
            disabled_toolsets=None,
            _skip_mcp_refresh=False,
            compression_enabled=False,
            context_compressor=types.SimpleNamespace(
                protect_first_n=2,
                protect_last_n=2,
                should_compress=lambda *_a, **_k: False,
                should_compress_info=lambda *_a, **_k: (False, None),
            ),
            _cached_system_prompt='STATIC_SYSTEM_PROMPT',
            _memory_store=None,
            _memory_manager=None,
            _memory_nudge_interval=0,
            _turns_since_memory=0,
            _user_turn_count=0,
            _todo_store=SimpleNamespace(has_items=lambda: False),
            _tool_guardrails=SimpleNamespace(reset_for_turn=lambda: None),
            _compression_warning=None,
            _emit_warning=lambda *_a, **_k: None,
            _last_ctx_overflow_warn=None,
            _interrupt_requested=False,
            _memory_write_origin='assistant_tool',
            _stream_context_scrubber=None,
            _stream_think_scrubber=None,
            _pending_cli_user_message=None,
            _session_persist_lock=threading.RLock(),
            _session_title_hint='Bot Chat',
            persistence=SimpleNamespace(scope=SimpleNamespace(profile_dir=bot_home), read_only=True),
            _ensure_db_session=lambda: None,
            _restore_primary_runtime=lambda: None,
            _cleanup_dead_connections=lambda: False,
            _emit_status=lambda *_a, **_k: None,
            _replay_compression_warning=lambda: None,
            _hydrate_todo_store=lambda *_a, **_k: None,
            _safe_print=lambda *_a, **_k: None,
            _persist_session=lambda *_a, **_k: None,
        )

        pre_compaction_history = [
            {'role': 'user', 'content': '教我求最大公因数'},
            {'role': 'assistant', 'content': '示范：先看 10/15/4；接下来练习：试试 6/9/2？'},
        ]

        # Simulate compaction wiping messages inside run_turn_start_compaction:
        # _personal_chat_note must still receive the pre-compaction recent_history snapshot.
        from agent.turn_context_compaction import CompactionOutcome

        def _fake_compact(ag, *, messages, active_system_prompt, conversation_history, current_turn_user_idx, **_kw):
            summary_row = {
                'role': 'user',
                'content': '## Context Recovery\ncompacted',
                '_compressed_summary': True,
                'display_kind': 'hidden',
            }
            cur_row = messages[current_turn_user_idx]
            return CompactionOutcome(
                messages=[summary_row, cur_row],
                active_system_prompt=active_system_prompt,
                conversation_history=[summary_row],
                current_turn_user_idx=1,
                compressed=True,
            )

        with (
            patch('agent.auxiliary_client.set_runtime_main', lambda *_a, **_k: None),
            patch('agent.turn_context_compaction.run_turn_start_compaction', side_effect=_fake_compact),
        ):
            ctx = build_turn_context(
                agent=agent,
                user_message='继续',
                system_message=None,
                conversation_history=pre_compaction_history,
                task_id='task-1',
                stream_callback=None,
                persist_user_message=None,
                restore_or_build_system_prompt=lambda *_a, **_k: None,
                install_safe_stdio=lambda: None,
                sanitize_surrogates=lambda s: s,
                summarize_user_message_for_log=lambda s: s,
                set_session_context=lambda _sid: None,
                set_current_write_origin=lambda _o: None,
                ra=lambda: SimpleNamespace(_set_interrupt=lambda *_a, **_k: None),
            )

        assert ctx.active_system_prompt == 'STATIC_SYSTEM_PROMPT'
        cur_msg = ctx.messages[ctx.current_turn_user_idx]
        assert cur_msg['content'] == '继续'
        assert '10/15/4' in cur_msg['api_content']
        assert '6/9/2' in cur_msg['api_content']
        assert '适应性提示' in cur_msg['api_content']
        assert len(adapted_calls) == 1
        assert adapted_calls[0][1] == '继续'

        # Non-human gates must never invoke adaptation_note or working memory.
        adapted_calls.clear()
        agent.platform = 'cron'
        assert _personal_chat_note(agent, '继续', 't-cron-platform') == ''
        agent.platform = 'local'
        agent._turn_author = {'is_bot': True}
        assert _personal_chat_note(agent, '继续', 't-bot') == ''
        agent._turn_author = None
        agent._turn_display_kind = 'internal_notification'
        assert _personal_chat_note(agent, '继续', 't-internal') == ''
        agent._turn_display_kind = None
        agent._turn_origin = 'process_notification'
        assert _personal_chat_note(agent, '继续', 't-origin') == ''
        agent._turn_origin = None
        assert _personal_chat_note(
            agent, '[Cronjob "daily" output — scheduled job, not the user.]\n报告', 't-cron-text'
        ) == ''
        assert adapted_calls == []

