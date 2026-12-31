"""Optional pytest -p plugin for macOS hosts with a system proxy.

The runner and hermetic fixture clear NO_PROXY. Set it after fixture setup so
the reserved .example test address stays on the upstream loopback fixture.
"""


def pytest_runtest_call(item):
    if item.path.name == "test_monitor_url_ssrf.py":
        item.funcargs["monkeypatch"].setenv("no_proxy", "127.0.0.1,localhost,monitor-public.example")
