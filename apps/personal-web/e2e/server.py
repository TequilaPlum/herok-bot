"""Serve a real, password-gated WebApp and the production bundle on one loopback origin."""

import asyncio
import os
import secrets
import socket
import sys
from pathlib import Path

import uvicorn
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


async def run(scratch: Path, listener: socket.socket) -> None:
    from scripts.desktop_rig.seed import home_dirs, isolated_env, model_config, link_install_record

    dirs = home_dirs(scratch)
    if len(sys.argv) == 3:
        dirs["hermes_home"] = Path(sys.argv[2])
    home = dirs["hermes_home"].resolve()
    link_install_record(home, ROOT)
    password = os.environ["PERSONAL_TEST_PASSWORD"]
    source_fixture = os.environ.get("PERSONAL_SOURCE_FIXTURE")
    mascots = os.environ.get("PERSONAL_MASCOTS")
    stored_chat = os.environ.get("PERSONAL_STORED_CHAT")
    long_chat = os.environ.get("PERSONAL_LONG_CHAT")
    env = isolated_env(dirs, scratch / "runtime")
    env["PYTHONPATH"] = os.environ.get("PYTHONPATH", str(ROOT))
    os.environ.clear()
    os.environ.update(env, UV_DEFAULT_INDEX="https://pypi.org/simple", HERMES_DISABLE_LAZY_INSTALLS="1",
                      HERMES_DASHBOARD_BASIC_AUTH_USERNAME="owner", HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=password,
                      HERMES_DASHBOARD_SESSION_TOKEN=secrets.token_urlsafe(32), NO_PROXY="127.0.0.1,localhost")
    from personal_plugin.tests.rig import listening
    from personal_plugin.studio.forge import clone_bot

    # Keep the gateway socket bound until uvicorn takes it. The standalone fake
    # provider only accepts a port number, so ask the OS for an ephemeral one.
    port = listener.getsockname()[1]
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        provider = candidate.getsockname()[1]
    config = model_config(provider) + "\nplugins:\n  enabled: [hermes-personal]\n"
    (home / "plugins").mkdir()
    (home / "plugins/hermes-personal").symlink_to(ROOT / "personal_plugin", target_is_directory=True)
    (home / "config.yaml").write_text(config)
    if source_fixture:
        from personal_plugin.connectors.service import fetch_media
        from personal_plugin.connectors.registry import connector_for

        url = "https://x.com/research/status/42"
        payload = {"id_str": "42", "user": {"name": "研究小组"}, "text": "本周论文已发布",
                   "replies": [{"text": "有配套数据"}]}
        fetch_media(home, url, fetcher=lambda link: connector_for(link).fetch(link, http_get=lambda _: payload))
    for slug in ("atlas", "nova"):
        clone_bot(home, "default", slug, slug.title())
        (home / "profiles" / slug / "config.yaml").write_text(config)

    if mascots:
        for i, label in enumerate(("课程导师", "运动教练", "邮件管家", "巡检通知", "求职助手", "学业助理", "经营助手", "研究助理", "旅行顾问")):
            slug = f"bot-{i}"
            clone_bot(home, "default", slug, label)
            (home / "profiles" / slug / "config.yaml").write_text(config)

    if stored_chat:
        from personal_plugin.tests.rig import seed_chat
        from persistence_assembly import open_persistence, profile_scope
        from persistence.conversation.lineage import CompressionChild
        from persistence.conversation.messages import NewMessage
        from session_rules.turns import SUMMARY_PREFIX
        from tests.fixtures.storage_seed import seed_messages, seed_session

        atlas = home / "profiles" / "atlas"
        with open_persistence(profile_scope(home=atlas)) as store:
            seed_chat(store, atlas)
        nova = home / "profiles" / "nova"
        with open_persistence(profile_scope(home=nova)) as store:
            seed_session(store, "root", "desktop", title="Bot Chat", hidden=True, cwd=str(nova))
            carry = {"role": "assistant", "content": "压缩前回复", "timestamp": 2}
            seed_messages(store, "root", {"role": "user", "content": "原始请求", "timestamp": 1}, carry)
            summary = {"role": "user", "content": SUMMARY_PREFIX + "summary", "_compressed_summary": True}
            store.lineage.publish_compression_child(
                "root", CompressionChild(session_id="tip", source="desktop"),
                [NewMessage.from_live(summary), NewMessage.from_live(carry)], require_compression_lease=False,
            )
            seed_messages(store, "tip", {"role": "user", "content": "压缩后跟进"})

    with listening(["scripts/desktop_rig/fake_provider.py", str(provider), str(scratch / "calls.jsonl")],
                   provider, {**env, "UV_DEFAULT_INDEX": "https://pypi.org/simple"}):
        from gateway.config import GatewayConfig
        from gateway.run import GatewayRunner
        from gateway.run_runtime import initialize_gateway_runtime, reserve_profile_home, serve_profile_runtime
        from gateway.runtime_ownership import process_ownership
        from hermes_cli.plugins import discover_plugins

        profiles = [(d.name, d) for d in (home / "profiles").iterdir()]
        process_ownership.reserve([home, *(d for _, d in profiles)])
        settings = GatewayConfig(multiplex_profiles=True, sessions_dir=home / "sessions")
        settings._runtime_profile_homes = profiles
        runner = GatewayRunner(settings)
        if mascots:
            from tests.fixtures.storage_seed import seed_messages, seed_session

            store = runner.session_store.persistence
            seed_session(store, "proactive", "desktop", title="Bot Chat", hidden=True, cwd=str(home))
            image = home / "report.png"
            (scratch / "report.png").replace(image)
            seed_messages(
                store, "proactive",
                {"role": "user", "content": '[Cronjob "daily"]', "display_kind": "internal_notification"},
                {"role": "assistant", "content": "早上好，昨晚的采集已完成。"},
                {"role": "user", "content": "【服务巡检异常】请直接研判日志"},
                {"role": "user", "content": "Background Process Finished: job", "display_kind": "process_complete"},
                {"role": "assistant", "content": f"**巡检报告** 已生成。\n\nMEDIA:{image}"},
                {"role": "user", "content": "以下是最新收盘行情简报：数据"},
                {"role": "assistant", "content": "今日行情简报已整理，详情见上方报告。"},
                {"role": "user", "content": "以下是今日平台最新运营观测数据"},
            )
        if long_chat:
            from tests.fixtures.storage_seed import seed_messages, seed_session
            store = runner.session_store.persistence
            seed_session(store, "personal-long", "desktop", title="Bot Chat", hidden=True, cwd=str(home))
            seed_messages(store, "personal-long", *[
                {"role": "assistant" if i % 2 else "user", "content": f"历史消息 {i}"}
                for i in range(120)
            ])
        await initialize_gateway_runtime(runner)
        discover_plugins()
        from hermes_cli.web_server import app

        app.state.gateway_runner = runner
        app.state.session_authority = runner.session_authority
        app.state.bound_host = "127.0.0.1"
        app.state.bound_port = port
        app.state.ui_surface = "webapp"
        app.state.webapp_home = home
        app.state.auth_required = True
        static = StaticFiles(directory=Path(__file__).resolve().parents[1] / "dist", html=True)

        async def surface(scope, receive, send):
            if scope["path"] == "/api/webapp/socket-ticket":
                # Exercise newly forged profiles on the same owner with the loopback model only.
                async with adding:
                    for d in (home / "profiles").iterdir():
                        if d.is_dir() and not d.is_symlink() and d not in runner.session_authorities:
                            (d / "config.yaml").write_text(config)
                            reserve_profile_home(runner, d.name, d)
                            await serve_profile_runtime(runner, d.name, d)
            handler = app if scope["path"].startswith(("/api/", "/auth/")) else static
            await handler(scope, receive, send)

        adding = asyncio.Lock()
        print(f"PERSONAL_ORIGIN=http://127.0.0.1:{port}", flush=True)
        server = uvicorn.Server(uvicorn.Config(surface, host="127.0.0.1", port=port, log_level="warning", access_log=False,
                    lifespan="off", timeout_graceful_shutdown=2))
        try:
            await server.serve(sockets=[listener])
        finally:
            runner.session_store.close_all_db_handles()
            runner.close_all_session_db_handles()
            process_ownership.close()


if __name__ == "__main__":
    with socket.socket() as gateway_socket:
        gateway_socket.bind(("127.0.0.1", 0))
        asyncio.run(run(Path(sys.argv[1]), gateway_socket))
