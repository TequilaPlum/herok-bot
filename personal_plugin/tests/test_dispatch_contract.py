"""Measure SDK coverage with an observer installed only in a disposable profile."""

import json
import os
from types import SimpleNamespace

from personal_plugin.tests.rig import listening, rig_home
from scripts.desktop_rig.procs import allocate_ports

OBSERVER = """
from hermes_sdk import Plugin, middleware

plugin = Plugin()

def record(ctx, stage, name):
    with (ctx.services.profile_home / 'observed').open('a') as events:
        print(stage, name, file=events)

@plugin.middleware(middleware.tool_request)
def requested(ctx, event):
    record(ctx, 'request', event.tool_name)

@plugin.middleware(middleware.tool_execution)
def executed(ctx, event, next_call):
    record(ctx, 'execute', event.tool_name)
    if event.tool_name == "message_agent":
        (ctx.services.profile_home / 'outbound').write_text(event.args["message"])
    return next_call()
"""


def test_review_and_inline_dispatch_vs_cron(tmp_path, monkeypatch):
    port, = allocate_ports(1, set())
    home, base = rig_home(tmp_path, port)
    monkeypatch.setenv("HERMES_HOME", str(home))
    observer = home / "plugins" / "observer"
    observer.mkdir()
    (observer / "plugin.yaml").write_text("name: observer\nversion: 1.0.0\n")
    (observer / "__init__.py").write_text(OBSERVER)
    config = home / "config.yaml"
    settings = json.loads(config.read_text())
    settings["plugins"]["enabled"].append("observer")
    config.write_text(json.dumps(settings))

    from agent import background_review as review
    from bots import live_delivery
    from cron.scheduler_delivery import _deliver_to_bot_chat
    from hermes_cli.plugins import discover_plugins
    from run_agent import AIAgent

    discover_plugins()
    log = tmp_path / "calls.jsonl"
    events = home / "observed"
    sample = home / "sample.txt"
    sample.write_text("review sample")
    with listening(["scripts/desktop_rig/fake_provider.py", str(port), str(log)], port, os.environ.copy()):
        parent = AIAgent(api_key="fake", provider="custom", base_url=base, model="fake-model",
                         enabled_toolsets=["file"], quiet_mode=True, skip_context_files=True, skip_memory=True)
        try:
            # A combined automatic review selects the memory prompt and admits read_file.
            parent._MEMORY_REVIEW_PROMPT = "rig-tool-call: " + json.dumps({
                "name": "read_file", "arguments": {"path": str(sample)},
            })
            state = review._ReviewForkState()
            review._run_review_fork(parent, [], "skill prompt", {}, None, state, review_memory=True)
            assert any("review sample" in str(m["content"]) for m in state.review_messages if m["role"] == "tool")
            assert events.read_text().splitlines() == ["request read_file", "execute read_file"]

            # No roster exists here. The real inline handler must refuse before any transport.
            parent.valid_tool_names.add("message_agent")
            call = SimpleNamespace(id="dm", type="function", function=SimpleNamespace(
                name="message_agent", arguments=json.dumps({"target": "other", "message": "test token=abcdef"})))
            messages = []
            parent._execute_tool_calls_sequential(SimpleNamespace(content="", tool_calls=[call]), messages, "task")
            assert "Bot Chat" in str(messages)
            assert (home / "outbound").read_text() == "test [REDACTED]"
            assert events.read_text().splitlines()[-2:] == ["request message_agent", "execute message_agent"]
        finally:
            parent.close()

    # Observe the final transport boundary only. No message leaves the test profile.
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert any(c["last_role"] == "tool" and c["model"] == "fake-model" for c in calls)
    before = events.read_text()
    monkeypatch.setattr(live_delivery, "find_canonical_live_owner", lambda home: {"session_id": "test"})

    def settle(home, owner, message, *, delivery_id, presentation):
        assert "sample result" in message and presentation == "notice"
        return {"message": message, "status": "settled", "delivery_id": delivery_id}

    monkeypatch.setattr(live_delivery, "deliver_to_live_owner", settle)
    job: dict = {"id": "test", "name": "sample", "execution_id": "one", "severity": "urgent"}
    assert _deliver_to_bot_chat(job, "sample result", "") is None
    assert job["_bot_chat_delivery_receipts"]["bot-chat:(own)"]["status"] == "settled"
    assert events.read_text() == before
