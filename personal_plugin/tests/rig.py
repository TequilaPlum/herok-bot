"""Bounded loopback servers shared by the gateway and dispatch contract tests."""

import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from personal_plugin.install_dev import install_dev
from scripts.desktop_rig.procs import port_is_free
from tests.waiting import wait_until

ROOT = Path(__file__).resolve().parents[2]


def rig_home(parent: Path, port: int) -> tuple[Path, str]:
    base = f"http://127.0.0.1:{port}/v1"
    model = {"default": "fake-model", "provider": "custom", "base_url": base, "api_key": "fake"}
    return install_dev(parent, model=model), base


@contextmanager
def listening(args, port, env):
    child = subprocess.Popen([sys.executable, *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL)
    try:
        def ready():
            assert child.poll() is None, f"{args[0]} exited before binding"
            return not port_is_free(port)

        wait_until(ready, timeout=45, what=f"{args[0]} on loopback")
        yield
    finally:
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def seed_chat(store, home: Path):
    from tests.fixtures.storage_seed import seed_messages, seed_session

    sid = seed_session(store, "stored-chat", "desktop", title="Bot Chat", hidden=True, cwd=str(home))
    seed_messages(store, sid,
                  {"role": "user", "content": "上次的巡检"},
                  {"role": "assistant", "content": "", "tool_calls": [
                      {"id": "probe", "type": "function", "function": {"name": "status", "arguments": "{}"}},
                  ]},
                  {"role": "tool", "content": "internal", "tool_call_id": "probe"},
                  {"role": "assistant", "content": "**是否需要介入**：当前无异常告警 MEDIA:/tmp/report.pdf"})
    for index in range(125):
        seed_session(store, f"job-{index}", "cron")
