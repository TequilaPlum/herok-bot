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
