"""Offline contracts for the SDK entry points, profile isolation and incremental extraction."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from hermes_sdk import turn
from hermes_sdk.commands import IdleTask
from hermes_sdk.services import Completion, LlmService, SessionMessage, SessionStoreError
from hermes_sdk.surface import PromptSession, SystemPromptSection
from hermes_sdk.testing import FakeLlm, FakeServices, FakeSession, TestHost

from personal_plugin import plugin
from personal_plugin.memory.distill_state import DistillState, status
from personal_plugin.memory.distiller import DISTILL_SCHEMA, distill_bot
from personal_plugin.memory.event_bus import EventBus
from personal_plugin.memory.private_memory import PrivateMemory
from personal_plugin.memory.shared_core import SharedCore
from personal_plugin.proactive.health import health_lamps
from personal_plugin.storage import shared_root, stamp
from personal_plugin.tests.test_chat import info, reader

NOW = datetime(2030, 5, 2, 18, tzinfo=UTC)
FUTURE = stamp(NOW + timedelta(days=2))


def plan():
    return dict(
        shared_facts=[dict(id=None, category="preference", title="Language", content="中文")],
        key_events=[dict(id=None, title="面试", summary="视频面试", event_time=FUTURE, importance="high")],
        private_memories=[dict(topic_key="辅导", content="先练习再讲解", tier="P1", expires_at=None)],
        team_shares=[dict(topic="面试", summary="周六面试，请调整计划", target_bots=["coach"])],
    )


def model(reply):
    llm = Mock(spec=LlmService)
    llm.structured.return_value = Completion("{}", "fake", data=reply)
    return llm


@pytest.fixture
def setup(tmp_path):
    coach = tmp_path / "profiles/coach"
    coach.mkdir(parents=True)
    (coach / "profile.yaml").write_text("display_name: 导师\ndescription: 面试辅导\n")
    folder = tmp_path / "memories"
    folder.mkdir()
    (folder / "USER.md").write_text("用户画像 password=hunter")
    (folder / "MEMORY.md").write_text("记忆正文")
    rows = [
        SessionMessage("user", "面试改期", 10, message_id="1"),
        SessionMessage("assistant", "已收到", 11, message_id="2"),
        SessionMessage("tool", "tool-only", 12),
        SessionMessage("assistant", " ", 13),
        SessionMessage("user", "[cron] nightly", 14),
        SessionMessage("assistant", "HEARTBEAT_OK", 15),
    ]
    return tmp_path, reader({"root": rows}), rows, model(plan())


def test_bootstrap_and_incremental_deltas(setup):
    home, sessions, rows, llm = setup
    root = shared_root(home)
    result = distill_bot(home, sessions, llm, now=NOW)
    assert result["last_status"] == "ok", result["last_error"]
    assert result["last_counts"] == dict(
        shared_facts=1, key_events=1, private_memories=1, team_shares=1, pruned=0
    )
    assert SharedCore(root).facts()[0]["content"] == "中文"
    assert SharedCore(root).events()[0]["title"] == "面试"
    assert PrivateMemory(home).memories()[0]["topic_key"] == "辅导"
    assert not PrivateMemory(home / "profiles/coach").memories()
    assert len(EventBus(root).query_unread_for_bot("coach", now=NOW)) == 1
    args, kwargs = llm.structured.call_args
    assert kwargs["schema"] == DISTILL_SCHEMA and kwargs["purpose"] == "personal_memory_distill"
    assert kwargs["temperature"] == 0.1 and kwargs["max_tokens"] == 2048
    prompt = str(args[1])
    assert all(
        x in prompt for x in ("用户画像", "记忆正文", "面试改期", "已收到", "导师", "面试辅导", "+08:00")
    )
    assert not any(x in prompt for x in ("hunter", "nightly", "tool-only", "HEARTBEAT"))
    assert distill_bot(home, sessions, llm, now=NOW)["last_status"] == "skipped"
    llm.structured.assert_called_once()
    rows.append(SessionMessage("user", "改到周日", 16, message_id="3"))
    assert not any(distill_bot(home, sessions, llm, now=NOW)["last_counts"].values())
    context, *delta = llm.structured.call_args.args[1]
    assert "改到周日" in str(delta) and "面试改期" not in str(delta) and "用户画像" not in str(delta)
    assert json.loads(context)["shared_facts"][0]["title"] == "Language"
    assert len(PrivateMemory(home).versions()) == len(EventBus(root).feed()) == 1
    (home / "memories/USER.md").write_text("新内容")
    distill_bot(home, sessions, llm, now=NOW)
    assert "新内容" in str(llm.structured.call_args.args[1]) and "改到周日" not in str(
        llm.structured.call_args.args[1]
    )


def test_prune_on_idle_and_filter_bad_dates(tmp_path):
    core = SharedCore(shared_root(tmp_path))
    for hours in (-25, -24, 48):
        core.save_event(str(hours), "", NOW + timedelta(hours=hours))
    core.save_fact("identity", "工作", "研究员")
    llm = model(plan())
    sessions = reader({"root": []})
    result = distill_bot(tmp_path, sessions, llm, now=NOW)
    assert result["last_counts"]["pruned"] == 1 and result["last_status"] == "skipped"
    llm.structured.assert_not_called()
    assert len(core.facts()) == 1 and [e["title"] for e in core.events()] == ["-24", "48"]
    data = plan()
    data["key_events"] = [
        dict(data["key_events"][0], event_time=t)
        for t in ("no date", "2031-02-01T11:00", stamp(NOW - timedelta(days=2)))
    ]
    data["private_memories"][0].update(tier="P2", expires_at=stamp(NOW - timedelta(days=1)))
    sessions = reader({"root": [SessionMessage("user", "过去", 4)]})
    result = distill_bot(tmp_path, sessions, model(data), now=NOW)
    assert result["last_status"] == "ok"
    assert len(core.events()) == 2 and not PrivateMemory(tmp_path).memories(NOW)


def test_tombstones_survive_new_material_and_case_changes(setup):
    home, sessions, rows, llm = setup
    core, private = SharedCore(shared_root(home)), PrivateMemory(home)
    distill_bot(home, sessions, llm, now=NOW)
    core.revoke("facts", core.facts()[0]["id"])
    core.revoke("events", core.events()[0]["id"])
    private.forget(private.memories()[0]["id"])
    rows.append(SessionMessage("user", "重新检查", 17))
    data = plan()
    data["shared_facts"][0].update(content="  中文 ", title="新标题")
    data["key_events"][0].update(title="  面试 ", summary="改写")
    data["private_memories"][0].update(topic_key="新主题")
    result = distill_bot(home, sessions, model(data), now=NOW)
    assert result["last_status"] == "ok" and not any(result["last_counts"].values())
    assert not core.facts() and not core.events() and not private.memories()


def test_normalized_title_update_id_and_scoped_facts(setup):
    home, sessions, rows, llm = setup
    core = SharedCore(shared_root(home))
    existing = core.save_fact("goal", "  ＬＡＮＧＵＡＧＥ ", "英文", tags=["profile"])
    hidden = core.save_fact("goal", "secret scope", "仅导师可见", allowed_bots=["coach"])
    data = plan()
    data["shared_facts"].append(dict(data["shared_facts"][0], title="secret scope"))
    distill_bot(home, sessions, model(data), now=NOW)
    (row,) = core.facts("default")
    assert row["id"] == existing["id"] and row["content"] == "中文" and row["tags"] == ["profile"]
    rows.append(SessionMessage("user", "偏好变化", 16))
    data["shared_facts"][0].update(id=row["id"], title="语言", content="双语")
    data["shared_facts"][1].update(id=hidden["id"])
    llm = model(data)
    distill_bot(home, sessions, llm, now=NOW)
    assert "仅导师可见" not in str(llm.structured.call_args)
    assert len(core.facts()) == 2 and core.facts("default")[0]["content"] == "双语"
    assert hidden in core.facts()


def test_hard_secrets_and_invalid_recipients_are_dropped(setup):
    home, sessions, _, _ = setup
    data = plan()
    data["shared_facts"][0]["content"] = "sk-proj-abcdef12345"
    data["key_events"][0]["summary"] = "password=123456"
    data["private_memories"][0]["topic_key"] = "Bearer abcdef"
    data["team_shares"].extend(
        dict(data["team_shares"][0], target_bots=[v]) for v in ("*", "ghost", "default")
    )
    data["team_shares"][0]["summary"] = "api_key=unexpected"
    result = distill_bot(home, sessions, model(data), now=NOW)
    assert result["last_status"] == "ok" and not any(result["last_counts"].values())
    assert not EventBus(shared_root(home)).feed() and not PrivateMemory(home).memories()


@pytest.mark.parametrize("failure", ["reader", "provider", "invalid"])
def test_retry_without_advancing_cursors_or_recording_payloads(setup, failure):
    home, sessions, _, llm = setup
    if failure == "reader":
        sessions.list.side_effect = SessionStoreError("password=hunter")
    elif failure == "provider":
        llm.structured.side_effect = TimeoutError("password=hunter")
    else:
        llm = model(dict(plan(), extra="password=hunter"))
    result = distill_bot(home, sessions, llm, now=NOW)
    assert result["last_status"] == "error" and "hunter" not in str(status(home))
    assert not DistillState(shared_root(home)).cursors("default")
    assert health_lamps(home)["distiller"]["status"] == "error"
    sessions.list.side_effect = None
    retry = model(plan())
    assert distill_bot(home, sessions, retry, now=NOW)["last_status"] == "ok"
    assert "面试改期" in str(retry.structured.call_args)
    assert health_lamps(home)["distiller"]["status"] == "ok"


def test_profile_lock_excludes_overlap_but_not_peers(setup):
    home, sessions, _, llm = setup
    entered = threading.Event()
    release = threading.Event()

    def block(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return Completion("{}", "fake", data=plan())

    llm.structured.side_effect = block
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(distill_bot, home, sessions, llm, now=NOW)
        try:
            assert entered.wait(5)
            assert distill_bot(home, sessions, llm, now=NOW)["last_status"] == "skipped"
            other = distill_bot(home / "profiles/coach", sessions, model(plan()), now=NOW)
            assert other["last_status"] == "ok"
            llm.structured.assert_called_once()
        finally:
            release.set()
        assert task.result(timeout=5)["last_status"] == "ok"


def test_bounded_chat_and_force_does_not_replay_legacy(setup):
    home, _, _, llm = setup
    rows = [SessionMessage("user", str(i) + "!" * 399, i, message_id=str(i)) for i in range(60)]
    sessions = reader({"root": rows})
    distill_bot(home, sessions, llm, now=NOW)
    chat = llm.structured.call_args.args[1][3:]
    assert 1 < len(chat) <= 30 and len("\n".join(chat)) <= 10000
    assert "59!" in chat[-1] and "user: 29!" not in str(chat)
    result = distill_bot(home, sessions, llm, now=NOW, force=True)
    assert result["last_status"] == "ok" and llm.structured.call_count == 2
    assert "用户画像" not in str(llm.structured.call_args)
    sessions.list.return_value = (info("else", "unrelated"),)
    assert distill_bot(home, sessions, llm, now=NOW)["last_status"] == "skipped"


def test_sdk_prompt_idle_and_turn_declarations(setup):
    home, sessions, _, llm = setup
    (section,) = [item for item in plugin.surfaces if isinstance(item, SystemPromptSection)]
    (task,) = [item for item in plugin.extensions if isinstance(item, IdleTask)]
    from personal_plugin.memory.team import LIMIT

    assert section.id == "team-coordination" and section.max_chars == LIMIT
    assert (task.name, task.interval_hours, task.min_idle_hours, task.first_run) == (
        "memory-distill",
        1,
        0.25,
        "immediate",
    )
    assert turn.end in [s.hook for s in plugin.subscriptions]
    with FakeServices(profile_home=home, sessions=sessions, llm=FakeLlm(structured=llm.structured)) as fake:
        services = fake.to_services()
        prompt = section.content(PromptSession(), services)
        assert all(word in prompt for word in ("coach", "导师", "面试辅导", "share_to_team", "create_bot"))
        assert "default" not in prompt and not shared_root(home).exists()
        for n in range(80):
            (home / f"profiles/other{n}").mkdir()
        assert len(section.content(PromptSession(), services)) <= LIMIT
        assert "更新" in task.callback(services, None)
        assert "无新增" in task.callback(services, None)
        llm.structured.assert_called_once()


def test_turn_throttle_and_background_profile_binding(setup, monkeypatch):
    home, sessions, _, llm = setup
    from personal_plugin.memory import distiller

    workers = []
    original = threading.Thread

    def capture(**kwargs):
        thread = original(**kwargs)
        workers.append(thread)
        return thread

    with TestHost(
        plugin,
        services=FakeServices(
            profile_home=home,
            session=FakeSession("chat"),
            sessions=sessions,
            llm=FakeLlm(structured=llm.structured),
        ),
    ) as host:
        monkeypatch.setattr(distiller.threading, "Thread", capture)
        for platform in ("cron", "webhook", "subagent", "local", "local"):
            host.fire_hook(turn.end, dict(platform=platform, completed=True))
        assert not workers
        host.fire_hook(turn.end, dict(platform="local", completed=True))
        assert workers[0].daemon
        workers[0].join(5)
        assert not workers[0].is_alive() and status(home)["last_status"] == "ok"
        (home / "memories/USER.md").write_text("another update")
        for _ in range(3):
            host.fire_hook(turn.end, dict(platform="local", completed=True))
        for thread in workers:
            thread.join(5)
        llm.structured.assert_called_once()


def test_large_legacy_file_continues_but_completed_source_stays_idle(setup):
    home, sessions, _, llm = setup
    (home / "memories/USER.md").write_text("中" * 8000 + "尾部偏好")
    distill_bot(home, sessions, llm, now=NOW)
    assert "尾部偏好" not in str(llm.structured.call_args)
    distill_bot(home, sessions, llm, now=NOW)
    assert llm.structured.call_args.args[1][1:] == ["USER.md\n尾部偏好"]
    assert distill_bot(home, sessions, llm, now=NOW)["last_status"] == "skipped"
    assert llm.structured.call_count == 2


def test_partial_apply_retry_does_not_duplicate_rows_or_send_private_text(setup, monkeypatch):
    home, sessions, _, llm = setup
    private = PrivateMemory(home)
    private.remember("辅导", "不要告诉别人")
    data = plan()
    data["team_shares"].append(dict(topic="私有", summary="不要告诉别人", target_bots=["coach"]))
    llm = model(data)
    with monkeypatch.context() as temporary:
        temporary.setattr(EventBus, "publish_event", Mock(side_effect=OSError("storage failed")))
        assert distill_bot(home, sessions, llm, now=NOW)["last_status"] == "error"
        assert not DistillState(shared_root(home)).cursors("default")
    # The first attempt stored the private revision before the event bus failed.
    data["team_shares"][-1]["summary"] = "先练习再讲解"
    result = distill_bot(home, sessions, llm, now=NOW)
    assert result["last_status"] == "ok" and sum(result["last_counts"].values()) == 1
    assert len(private.versions()) == 2 and len(EventBus(shared_root(home)).feed()) == 1


def test_turn_end_ignores_delegates_and_internal_sources(setup):
    home, sessions, _, llm = setup
    for session in (
        FakeSession(delegated_child=True),
        FakeSession(source="cron"),
        FakeSession(fork_origin="background_review"),
        FakeSession(turn_origin="delegation_result"),
    ):
        with TestHost(
            plugin,
            services=FakeServices(
                profile_home=home, session=session, sessions=sessions, llm=FakeLlm(structured=llm.structured)
            ),
        ) as host:
            for _ in range(3):
                host.fire_hook(turn.end, dict(completed=True))
    from personal_plugin.memory import distiller

    assert home not in distiller._TURNS
    llm.structured.assert_not_called()
