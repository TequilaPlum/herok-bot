"""Read-only dashboard history contracts across compression and SDK pagination."""

from unittest.mock import Mock

from hermes_sdk.services import SessionInfo, SessionMessage, SessionReader, SessionStoreError

from personal_plugin.dashboard.chat import plain_preview, read_history


def info(sid, title):
    return SessionInfo(sid, "desktop", title, None, 1, 2, 1)


def reader(pages):
    sessions = Mock(spec=SessionReader)
    sessions.list.return_value = (info("root", "Bot Chat"),)
    sessions.lineage.return_value = tuple(pages)

    def transcript(sid, *, limit, offset, view):
        assert view == "display" and 1 <= limit <= 100
        rows = pages[sid]
        end = max(0, len(rows) - offset)
        return rows[max(0, end - limit):end]

    sessions.transcript.side_effect = transcript
    return sessions


def test_compressed_history_skips_tools_and_paginates_newest_first():
    rows = [SessionMessage("user", str(i), float(i), message_id=str(i)) for i in range(140)]
    sessions = reader({
        "root": rows,
        "tip": [SessionMessage("assistant", "**完成**", 150, message_id="answer"),
                SessionMessage("assistant", " \n ", 151), SessionMessage("tool", "hidden", 152)],
    })
    sessions.list.side_effect = [(info("other", "Other"),) * 100, (info("root", "Bot Chat"),)]
    data = read_history(sessions, 999)
    assert sessions.list.call_args.kwargs["offset"] == 100
    assert data["root_session_id"] == "root" and data["session_id"] == "tip"
    assert [m["id"] for m in data["messages"]] == [str(i) for i in range(13, 140)] + ["answer"]
    assert data["preview"] == "完成"
    sessions.list.side_effect = None
    assert read_history(sessions, 0)["messages"] == data["messages"][-1:]


def test_no_unrelated_history_and_unavailable_store():
    sessions = reader({})
    sessions.list.return_value = (info("other", "Bot Chat backup"),)
    empty = {"session_id": "", "root_session_id": "", "messages": [], "preview": ""}
    assert read_history(sessions, 80) == empty
    sessions.lineage.assert_not_called()
    sessions.list.side_effect = SessionStoreError("not ready")
    assert read_history(sessions, 80) == empty
    sessions.transcript.assert_not_called()


def test_plain_preview():
    assert plain_preview('# 标题\n> **检测** __通过__ `ok` [报告](https://example.org) MEDIA:"a b.pdf"') == '标题 检测 通过 ok 报告'
    assert plain_preview("文" * 200) == "文" * 160


def test_rotated_tail_is_shown_once_without_handoff_or_losing_repeated_turns():
    sessions = reader({
        "root": [SessionMessage("user", "继续", 1, message_id="1"),
                 SessionMessage("assistant", "好的", 2, message_id="2")],
        "tip": [SessionMessage("user", "[CONTEXT COMPACTION — REFERENCE ONLY] Earlier turns condensed", 2),
                SessionMessage("assistant", "好的", 2, message_id="4"),
                SessionMessage("user", "继续", 3, message_id="5")],
    })
    data = read_history(sessions, 80)
    assert [m["text"] for m in data["messages"]] == ["继续", "好的", "继续"]
    assert [m["id"] for m in data["messages"]] == ["1", "2", "5"]


def test_triggers_never_replace_proactive_reply_in_history_preview_or_memory():
    from personal_plugin.memory.distiller import _dialogue

    triggers = [
        '[Cronjob "daily"]', '[Cronjob daily: scheduled job, not the user]',
        '[IMPORTANT: Background process 123]', 'Background Process Finished: exit 0',
        '[CONTEXT COMPACTION] earlier', '[CONTEXT SUMMARY]: earlier',
        '【系统巡检日报】原始数据', '【服务异常】请直接研判日志',
        '以下是最新市场收盘简报…', '以下是今日平台最新运营观测数据…',
    ]
    marker = '--- END OF CONTEXT SUMMARY — respond to the message below, not the summary above ---'
    rows = [
        SessionMessage('user', f'[CONTEXT SUMMARY]: old\n{marker}\n请告诉我结果', 1),
        SessionMessage('user', '[Cronjob 用法是什么？', 2),
        SessionMessage('assistant', '【系统巡检日报】**已完成**', 3, message_id='reply'),
        SessionMessage('user', f'[CONTEXT SUMMARY]: old\n{marker}\n{triggers[0]}', 4),
        *(SessionMessage('user', ' \n' + text, i + 5) for i, text in enumerate(triggers)),
    ]
    sessions = reader({'root': rows})
    assert read_history(sessions, 1)['preview'] == '【系统巡检日报】已完成'
    expected = ['请告诉我结果', '[Cronjob 用法是什么？', '【系统巡检日报】**已完成**']
    assert [m['text'] for m in read_history(sessions, 80)['messages']] == expected
    cursors = {}
    assert [line.split(': ', 1)[1] for line in _dialogue(sessions, cursors)] == expected
    assert _dialogue(sessions, cursors) == []


def test_sqlite_bootstrap_reads_lineage_filters_triggers_and_enforces_default_scope(tmp_path):
    import json
    import sqlite3

    from personal_plugin.dashboard.chat import bootstrap_histories
    from personal_plugin.studio.blueprints import generate_blueprint
    from personal_plugin.studio.forge import forge_bot

    # Default bot with compressed lineage, quote metadata, and synthetic triggers
    db = tmp_path / "state.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT, title TEXT, parent_session_id TEXT, started_at REAL)"
    )
    conn.execute(
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, "
        "timestamp REAL, display_kind TEXT, display_metadata TEXT, active INTEGER DEFAULT 1, _compressed_summary INTEGER DEFAULT 0)"
    )
    conn.execute("INSERT INTO sessions VALUES ('root', 'desktop', 'Bot Chat', NULL, 100)")
    conn.execute("INSERT INTO sessions VALUES ('tip', 'desktop', NULL, 'root', 200)")
    reply = json.dumps({"reply_to": {"author": "assistant", "excerpt": "第一段", "row_id": 2}})
    rows = [
        ("root", "user", "[Cronjob \"daily\"]", 101, "internal_notification", None, 1, 0),
        ("root", "assistant", "第一段结论", 102, None, None, 1, 0),
        ("tip", "user", "【系统巡检日报】原始数据", 201, None, None, 1, 0),
        ("tip", "user", "展开说明", 202, "user", reply, 1, 0),
        ("tip", "assistant", "**最终报告**", 203, None, None, 1, 0),
    ]
    conn.executemany(
        "INSERT INTO messages (session_id, role, content, timestamp, display_kind, display_metadata, active, _compressed_summary) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()

    bp = generate_blueprint("饮食管理", "custom")
    forge_bot(tmp_path, bp)

    result = bootstrap_histories(tmp_path, limit=30)
    default_chat = result["bots"]["default"]
    assert default_chat["root_session_id"] == "root" and default_chat["session_id"] == "tip"
    assert [m["text"] for m in default_chat["messages"]] == ["第一段结论", "展开说明", "**最终报告**"]
    assert default_chat["messages"][1]["display_metadata"]["reply_to"]["excerpt"] == "第一段"
    assert default_chat["preview"] == "最终报告"

    new_bot = result["bots"][bp.slug]
    assert len(new_bot["messages"]) == 1 and new_bot["messages"][0]["role"] == "assistant"

    import pytest

    with pytest.raises(PermissionError):
        bootstrap_histories(tmp_path / "profiles" / bp.slug, limit=30)
