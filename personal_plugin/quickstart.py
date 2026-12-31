"""Run the same isolated, one-origin local gateway as the browser acceptance suite."""

import argparse
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps/personal-web"
API = "/api/plugins/hermes-personal"


def build_web():
    if not (WEB / "node_modules/.bin/vite").is_file():
        subprocess.run(
            ["pnpm", "install", "--ignore-workspace", "--frozen-lockfile"],
            cwd=WEB,
            check=True,
            timeout=180,
        )
    index = WEB / "dist/index.html"
    inputs = [
        WEB / name
        for name in (
            "src",
            "public",
            "index.html",
            "package.json",
            "pnpm-lock.yaml",
            "vite.config.ts",
        )
    ]
    if not index.exists() or any(
        p.stat().st_mtime > index.stat().st_mtime
        for path in inputs
        for p in (path.rglob("*") if path.is_dir() else [path])
    ):
        subprocess.run(["pnpm", "run", "build"], cwd=WEB, check=True, timeout=120)


def wait_ready(child, log):
    deadline = time.monotonic() + 60
    origin = ""
    with log.open() as output:
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError(
                    f"Gateway exited before startup ({child.returncode})"
                )
            if not origin:
                for line in output:
                    if line.startswith("PERSONAL_ORIGIN="):
                        origin = line.strip().split("=", 1)[1]
                        break
            if origin:
                parsed = urlsplit(origin)
                if (
                    parsed.hostname != "127.0.0.1"
                    or parsed.scheme != "http"
                    or not parsed.port
                ):
                    raise RuntimeError("Expected a loopback gateway")
                try:
                    page = httpx.get(origin, timeout=2, trust_env=False)
                    if (
                        page.status_code == 200
                        and "<title>Hermes 私人助理</title>" in page.text
                    ):
                        return origin
                except httpx.TransportError:
                    pass
            time.sleep(0.1)
    raise TimeoutError("Gateway did not serve personal-web within 60 seconds")


def smoke(origin, password):
    with httpx.Client(base_url=origin, trust_env=False, timeout=15) as client:
        if client.get(API + "/health").status_code != 401:
            raise RuntimeError("Expected a password-protected gateway")
        client.post(
            "/auth/password-login",
            json={"provider": "basic", "username": "owner", "password": password},
        ).raise_for_status()
        health = client.get(API + "/health").raise_for_status().json()
        platforms = client.get(API + "/connectors/platforms").raise_for_status().json()
        names = sorted(row["platform"] for row in platforms)
        if (
            health.get("plugin") != "hermes-personal"
            or health.get("status") != "ok"
            or names != ["bilibili", "douyin", "reddit", "x"]
        ):
            raise RuntimeError("Unexpected plugin or platform response")
        print(
            "PASS / personal-web 200 | anonymous 401 | login 200 | health 200 | platforms 200 "
            + ", ".join(names)
        )


def run(scratch, home, smoke_only):
    password = secrets.token_urlsafe(18)
    log = scratch / "gateway.log"
    args = [sys.executable, str(WEB / "e2e/server.py"), str(scratch)]
    if home:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if home.is_symlink() or any(home.iterdir()):
            raise ValueError("--home requires a fresh empty directory")
        args.append(str(home.resolve()))
    env = dict(
        os.environ,
        PERSONAL_TEST_PASSWORD=password,
        PERSONAL_LONG_CHAT="",
        PERSONAL_SOURCE_FIXTURE="",
        UV_DEFAULT_INDEX="https://pypi.org/simple",
    )
    with log.open("w") as stdout:
        child = subprocess.Popen(
            args,
            cwd=ROOT,
            env=env,
            stdout=stdout,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            origin = wait_ready(child, log)
            if smoke_only:
                smoke(origin, password)
            else:
                print(
                    f"{origin}\n账号 owner\n密码 {password}\n按 Ctrl+C 退出本地演示",
                    flush=True,
                )
                if child.wait():
                    raise RuntimeError("Gateway stopped unexpectedly")
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            # Also reap a provider left behind if startup failed before uvicorn took over.
            if os.name == "posix":
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--smoke", action="store_true")
    parser.add_argument("--home", type=Path)
    options = parser.parse_args()
    build_web()
    with tempfile.TemporaryDirectory(prefix="personal-demo-") as directory:
        run(Path(directory), options.home, options.smoke)


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        main()
    except KeyboardInterrupt:
        pass
