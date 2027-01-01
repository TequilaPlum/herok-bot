"""Run the personal fork gates from the Hermes dev environment."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ruamel.yaml import YAML, YAMLError

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "patches/manifest.yaml"
TESTS = "personal_plugin/tests/"
SMOKE = "test_gateway_smoke.py"
FIELDS = ("path", "reason", "exit_condition", "status")


def git_paths(root: Path, *args: str) -> set[str]:
    result = subprocess.run(["git", *args, "-z"], cwd=root, check=True, capture_output=True, timeout=30)
    return {os.fsdecode(path) for path in result.stdout.split(b"\0") if path}


def matches(path: str, prefixes: list[str]) -> bool:
    return any(path.startswith(p) if p.endswith("/") else path == p for p in prefixes)


def resolve_base(root: Path, base: str) -> str:
    """Resolve branch merge-base when checking against a moving upstream ref."""
    if base == "upstream/main":
        probe = subprocess.run(
            ["git", "merge-base", "HEAD", base],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if probe.returncode == 0 and probe.stdout.strip():
            return probe.stdout.strip()
    return base


def patch_budget(root: Path, manifest: dict, base: str = "upstream/main") -> list[str]:
    """Check the complete tracked diff and new files. A rename must count the deleted side."""
    limit = manifest["max_upstream_files"]
    if type(limit) is not int or not 0 <= limit <= 5:
        raise ValueError("max_upstream_files must be an integer from 0 through 5")
    allowed = manifest["allowed_personal_prefixes"]
    ignored = manifest["ignored_local_untracked"]
    for values in (allowed, ignored):
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError("Expected a list of nonempty path prefixes")
    registered = set()
    if not isinstance(manifest["patches"], list):
        raise ValueError("patches must be a list")
    for patch in manifest["patches"]:
        if not isinstance(patch, dict):
            raise ValueError("Expected a patch mapping")
        missing = [k for k in FIELDS if not isinstance(patch.get(k), str) or not patch[k].strip()]
        if not isinstance(patch.get("upstream_pr_candidate"), bool):
            missing.append("upstream_pr_candidate")
        if missing:
            raise ValueError(f"{patch.get('path', '?')} missing or invalid: {', '.join(missing)}")
        if patch["path"] in registered:
            raise ValueError(f"Duplicate patch: {patch['path']}")
        registered.add(patch["path"])

    resolved = resolve_base(root, base)
    tracked = git_paths(root, "diff", "--name-only", "--no-renames", resolved)
    new = git_paths(root, "ls-files", "--others", "--exclude-standard")
    paths = tracked | {p for p in new if not matches(p, ignored)}
    changed = {p for p in paths if not matches(p, allowed)}
    errors = []
    if len(changed) > limit:
        errors.append(f"Over budget: {len(changed)}/{limit}")
    for label, files in (("Unregistered", changed - registered), ("Stale", registered - changed)):
        if files:
            errors.append(f"{label}: {', '.join(sorted(files))}")
    if errors:
        raise ValueError("\n".join(errors))
    return sorted(changed)


def budget() -> str:
    manifest = YAML(typ="safe").load(MANIFEST)
    paths = patch_budget(ROOT, manifest)
    return f"{len(paths)}/{manifest['max_upstream_files']} upstream files ({', '.join(paths)})"


def plugin(directory: Path = ROOT / "personal_plugin") -> str:
    from hermes_cli.plugin_validate import validate_plugin_dir

    if not (directory / "__init__.py").is_file():
        raise ValueError("Missing SDK entry point")
    report = validate_plugin_dir(directory, require_sdk=True)
    private = [w for w in report.warnings if "private core" in w.lower()]
    if not report.ok or private:
        raise ValueError("\n".join(report.failures + private))
    return "\n".join([f"{len(report.checks)} checks, 0 private core warnings", *report.warnings])


def run(args: list[str], *, cwd: Path = ROOT, timeout: int = 300) -> str:
    result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", timeout=timeout, check=False)
    if result.returncode:
        raise ValueError(f"{' '.join(args)} exited {result.returncode}\n{result.stdout}")
    return result.stdout.strip()


def tests(*, smoke_only: bool = False) -> str:
    target = TESTS + SMOKE if smoke_only else TESTS
    if not (ROOT / TESTS / SMOKE).is_file():
        raise ValueError(f"Missing required smoke test: {SMOKE}")
    return run(["scripts/run_tests.sh", target, "--fail-on-skip", "--file-retries", "0"])


def frontend() -> str:
    web = ROOT / "apps/personal-web"
    return "\n".join(run(["pnpm", "run", step], cwd=web) for step in ("typecheck", "lint", "boundary", "build"))


def e2e() -> str:
    return run(["pnpm", "run", "e2e"], cwd=ROOT / "apps/personal-web", timeout=480)


GATES = {"budget": budget, "plugin": plugin, "tests": tests, "frontend": frontend, "e2e": e2e,
         "smoke": lambda: tests(smoke_only=True)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--step", choices=GATES, action="append", help="Repeatable. tests includes smoke.")
    options = parser.parse_args()
    results = {}
    for name in options.step or ("budget", "plugin", "tests", "frontend", "e2e"):
        try:
            detail = GATES[name]()
            status = "PASS"
        except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError, YAMLError) as exc:
            status, detail = "FAIL", str(exc)
        results[name] = {"status": status, "detail": detail}
        if not options.json:
            print(f"{name}: {status} {detail}", flush=True)
    ok = all(item["status"] != "FAIL" for item in results.values())
    if options.json:
        print(json.dumps({"ok": ok, "steps": results}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    with TemporaryDirectory(prefix="personal-gates-") as home:
        # Isolate HERMES_HOME without replacing HOME: run_tests.sh (pm runtime store),
        # pnpm store, and Playwright browser caches all resolve under the real HOME.
        os.environ.update(HERMES_HOME=home, HERMES_DISABLE_LAZY_INSTALLS="1")
        sys.exit(main())
