"""Start the real Webapp ASGI routes on loopback, with the sign-in gate enabled."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import uvicorn

from agent.background_review import _plugin_skips_skill_review
from hermes_cli.plugins import discover_plugins


def serve(port: int) -> None:
    discover_plugins()
    # A dashboard entry can mount independently of SDK activation. Exercise the actual fork hook.
    parent = SimpleNamespace(model="fake-model", provider="custom", session_id="smoke", platform="cli")
    assert _plugin_skips_skill_review(parent, parent, False, True)
    from hermes_cli.web_server import app

    app.state.bound_host = "127.0.0.1"
    app.state.bound_port = port
    app.state.ui_surface = "webapp"
    app.state.webapp_home = Path(os.environ["HERMES_HOME"])
    app.state.auth_required = True
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False, log_level="warning", lifespan="off")


if __name__ == "__main__":
    serve(int(sys.argv[1]))
