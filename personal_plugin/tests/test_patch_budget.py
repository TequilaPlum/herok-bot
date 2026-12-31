"""Exercise real Git paths without changing the developer's index or creating commits."""

import subprocess

import pytest

from scripts.verify_personal import patch_budget


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True, timeout=10).strip()

    git("init", "-q")
    (tmp_path / "core.py").write_text("old")
    git("add", "core.py")
    base = git("write-tree")
    (tmp_path / "core.py").write_text("changed")
    manifest = {
        "max_upstream_files": 1,
        "allowed_personal_prefixes": ["personal_plugin/", "scripts/verify_personal.py"],
        "ignored_local_untracked": ["Task/"],
        "patches": [{"path": "core.py", "reason": "test", "exit_condition": "fixed",
                     "upstream_pr_candidate": True, "status": "active"}],
    }
    return tmp_path, manifest, base


def test_unregistered_tracked_change_fails(repo):
    root, manifest, base = repo
    manifest["patches"].clear()
    with pytest.raises(ValueError, match="Unregistered: core.py"):
        patch_budget(root, manifest, base)


def test_compliant_then_unregistered_untracked_change(repo):
    root, manifest, base = repo
    for directory in ("personal_plugin", "Task", "scripts"):
        (root / directory).mkdir()
        (root / directory / "verify_personal.py").touch()
    assert patch_budget(root, manifest, base) == ["core.py"]
    (root / "scripts/verify_personal.py.bak").touch()
    with pytest.raises(ValueError, match="(?s)Over budget: 2/1.*Unregistered: scripts/verify_personal.py.bak"):
        patch_budget(root, manifest, base)


def test_stale_and_incomplete_entries_fail(repo):
    root, manifest, base = repo
    (root / "core.py").write_text("old")
    with pytest.raises(ValueError, match="Stale: core.py"):
        patch_budget(root, manifest, base)
    del manifest["patches"][0]["exit_condition"]
    with pytest.raises(ValueError, match="exit_condition"):
        patch_budget(root, manifest, base)


def test_local_ignores_do_not_hide_tracked_deletions(repo):
    root, manifest, base = repo
    manifest["ignored_local_untracked"].append("core.py")
    manifest["patches"].clear()
    (root / "core.py").unlink()
    with pytest.raises(ValueError, match="Unregistered: core.py"):
        patch_budget(root, manifest, base)
