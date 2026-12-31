import pytest
from hermes_sdk import turn
from hermes_sdk.hooks import Json
from hermes_sdk.middleware import MiddlewareContext, ToolRequest
from hermes_sdk.testing import FakeServices, TestHost

from personal_plugin import plugin, protect_messages
from personal_plugin.handoff.brief import build_context_brief
from personal_plugin.handoff.store import Handoffs


def test_bounded_redacted_brief():
    brief = build_context_brief("写" * 900, ["password=mysecret", "Friday"], ["MEDIA:/tmp/file.pdf"], 2000)
    assert (
        len(brief) <= 600 and "mysecret" not in brief and "Friday" in brief and "MEDIA:/tmp/file.pdf" in brief
    )
    assert len(build_context_brief("goal", "fact", "file", 3)) == 3


def test_dispatch_and_bring_back(tmp_path):
    (tmp_path / "profiles" / "peer").mkdir(parents=True)
    store = Handoffs(tmp_path)
    with TestHost(plugin, services=FakeServices(profile_home=tmp_path)) as host:
        job = host.call_tool(
            "dispatch_task", dict(target_bot="peer", goal="write", artifacts="MEDIA:/report")
        )
    assert isinstance(job, dict)
    assert job["status"] == "queued"
    key = job["id"]
    with pytest.raises(ValueError):
        store.transition(key, "completed")
    assert store.transition(key, "running", target_session_id="two")["target_session_id"] == "two"
    assert store.transition(key, "needs_approval")["status"] == "needs_approval"
    store.transition(key, "running")
    assert (
        store.transition(key, "completed", result_summary="here token=private")["target_session_id"] == "two"
    )
    receipt = store.bring_back(key)
    assert "private" not in str(receipt) and "here" in receipt["card"]
    assert store.bring_back(key) == receipt
    with pytest.raises(ValueError):
        store.transition(key, "running")
    with pytest.raises(LookupError):
        store.create("dispatch_task", "missing", "test")

    def fail(item):
        assert item["status"] == "running"
        raise RuntimeError("Failed Bearer abcdefgh")

    failed = store.create("dispatch_task", "peer", "retry", runner=fail)
    assert failed["status"] == "failed" and "abcdefgh" not in failed["error"]


def test_todo_next_turn_only(tmp_path):
    peer = tmp_path / "profiles" / "peer"
    peer.mkdir(parents=True)
    payload = dict(session_id="two", user_message="hi", conversation_history=[], is_first_turn=True)
    with TestHost(plugin, services=FakeServices(profile_home=tmp_path)) as host:
        job = host.call_tool(
            "queue_todo", dict(target_bot="peer", goal="deliver", known_facts="password=secret")
        )
        assert "secret" not in str(job)
        assert host.fire_hook(turn.before_start, payload) == [None]
    with TestHost(plugin, services=FakeServices(profile_home=peer)) as host:
        result = host.fire_hook(turn.before_start, payload)[0]
        assert isinstance(result, dict) and "deliver" in result["context"]
        assert host.fire_hook(turn.before_start, payload) == [None]
    assert Handoffs(tmp_path).list()[0]["status"] == "running"


def test_message_middleware_preserves_permission_fields_and_native_target():
    args: dict[str, Json] = dict(
        target="peer",
        message="Use Bearer secret",
        constraints="password=mysecret",
        expecting="check ~/.ssh/id_rsa",
        expects_reply=False,
    )
    event = ToolRequest(tool_name="message_agent", args=args, original_args=args)
    with FakeServices() as services:
        ctx = MiddlewareContext("test", services.session.to_session_service(), services.to_services())
        result = protect_messages(ctx, event)
        assert protect_messages(ctx, ToolRequest(tool_name="other", args=args, original_args=args)) is None
    assert result is not None
    assert "secret" not in str(result.args) and ".ssh" not in str(result.args)
    assert result.args["target"] == "peer" and not result.args["expects_reply"]
    assert "secret" in str(event.original_args["message"])
