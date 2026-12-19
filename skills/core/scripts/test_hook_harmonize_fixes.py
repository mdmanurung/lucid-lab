"""Lifecycle hook fixes: interpreter choice, tracker folders, pointer, matchers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent
HOOKS = SCRIPTS.parent / "hooks"
ROOT = SCRIPTS.parents[2]
sys.path.insert(0, str(SCRIPTS))
pytestmark = pytest.mark.platform

import antigravity_hooks  # noqa: E402
import init_repo  # noqa: E402
import session_file_changes  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for name in ("MYCELIUM_PLUGIN_ROOT", "MYCELIUM_STATE_DIR", "MYCELIUM_HOOK_HOST",
                 "CLAUDE_PROJECT_DIR", "PLUGIN_ROOT", "LUCID_LAB_PYTHON"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MYCELIUM_KNOWLEDGE_DIR", str(tmp_path / "knowledge"))
    path = tmp_path / "repo"
    (path / ".living").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


def run(command, repo, payload, **env):
    result = subprocess.run(command, cwd=repo, input=json.dumps(payload), text=True,
                            capture_output=True, env={**os.environ, **env}, timeout=120)
    assert result.returncode == 0, result.stderr
    return result


def start(repo, **env):
    return run([str(HOOKS / "mycelium-health.sh")], repo,
               {"session_id": "s1", "cwd": str(repo), "source": "startup",
                "hook_event_name": "SessionStart"}, **env)


def old_python_path(tmp_path):
    """A PATH whose python3 is 3.6, as on RHEL 8."""
    bin_dir = tmp_path / "old-bin"
    bin_dir.mkdir()
    fake = bin_dir / "python3"
    fake.write_text('#!/bin/sh\n[ "$1" = -V ] && { echo "Python 3.6.8"; exit 0; }\nexit 1\n')
    fake.chmod(0o755)
    return bin_dir


def block_newer_pythons(bin_dir, names=("3.14", "3.13", "3.12", "3.11", "3.10")):
    """Put interpreters that do not run ahead of the real ones on PATH."""
    for name in names:
        fake = bin_dir / f"python{name}"
        fake.write_text("#!/bin/sh\nexit 1\n")
        fake.chmod(0o755)


@pytest.mark.skipif(sys.version_info < (3, 12), reason="llpy picks 3.12 or later")
def test_old_python3_gets_an_interpreter_from_llpy(repo, tmp_path):
    bin_dir = old_python_path(tmp_path)
    (bin_dir / "python3.14").symlink_to(sys.executable)
    start(repo, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert (repo / ".mycelium" / "run").is_dir()


def test_no_usable_python_is_said_once_at_session_start(repo, tmp_path):
    bin_dir = old_python_path(tmp_path)
    block_newer_pythons(bin_dir)
    result = start(repo, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                   LUCID_LAB_PYTHON=str(tmp_path / "missing"))
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "lifecycle tracking is off" in context


def test_python_3_11_is_found_when_llpy_finds_nothing(repo, tmp_path):
    bin_dir = old_python_path(tmp_path)
    block_newer_pythons(bin_dir, ("3.14", "3.13", "3.12"))
    (bin_dir / "python3.11").symlink_to(sys.executable)
    start(repo, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert (repo / ".mycelium" / "run").is_dir()


@pytest.mark.parametrize("old_python3", [False, True])
def test_an_override_older_than_3_10_is_not_used(repo, tmp_path, old_python3):
    override = tmp_path / "python3.6"  # runs, and prints no interpreter for the 3.10 probe
    override.write_text("#!/bin/sh\nexit 0\n")
    override.chmod(0o755)
    path = os.environ["PATH"]
    if old_python3:
        bin_dir = old_python_path(tmp_path)
        block_newer_pythons(bin_dir)
        path = f"{bin_dir}{os.pathsep}{path}"
    script = f'source "{HOOKS / "mycelium-hook-lib.sh"}"; echo "$MYCELIUM__PYTHON|$MYCELIUM__PYTHON_MISSING"'
    result = run(["bash", "-c", script], repo, {}, PATH=path, LUCID_LAB_PYTHON=str(override))
    assert result.stdout.strip() == ("python3|Python 3.6.8" if old_python3 else "python3|")


def test_session_start_refreshes_a_stale_plugin_root(repo):
    (repo / ".mycelium").mkdir()
    pointer = repo / ".mycelium" / "plugin-root"
    pointer.write_text("/gone/mycelium/0.1.0\n")
    start(repo)
    assert pointer.read_text().strip() == str(ROOT.resolve())


def test_tracker_folders_are_not_session_work(repo):
    work = ["labbook/notes.md", "labbook/run.sh", "src/todo/real.py", "todo/app.py",
            "todo/notes.md"]
    for name in ["todo/2026-01-01-x.md", "todo/TODO_REGISTRY.md", "labbook/2026-01-01.md", *work]:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
    changed = session_file_changes.collect_changes(repo, {"files": {}, "head": None})
    assert changed == work
    assert antigravity_hooks.tracker_ignores("labbook/2026-01-01.md")
    assert antigravity_hooks.tracker_ignores("todo/2026-01-01-x.md")
    assert not any(antigravity_hooks.tracker_ignores(name) for name in work)


def test_activity_tracker_counts_notebooks_and_skips_tracker_folders(repo):
    start(repo)
    for key, name in (("notebook_path", "a.ipynb"), ("file_path", "labbook/2026-01-01.md"),
                      ("file_path", "todo/2026-01-01-t.md"), ("file_path", "todo/app.py")):
        run([str(HOOKS / "mycelium-activity-tracker.sh")], repo,
            {"session_id": "s1", "cwd": str(repo), "hook_event_name": "PostToolUse",
             "tool_name": "NotebookEdit", "tool_input": {key: str(repo / name)}})
    found = list((repo / ".mycelium").rglob("mycelium-session-activity.tmp"))
    assert [p.read_text() for p in found] == ["a.ipynb\ntodo/app.py\n"]


def test_activity_tracker_is_registered_for_every_edit_tool():
    matchers = [m for _, m, script in init_repo.CLAUDE_HOOK_SPECS
                if script == "mycelium-activity-tracker.sh"]
    assert matchers == [init_repo.CLAUDE_EDIT_TOOLS_MATCHER]


def test_codex_dispatcher_hands_shell_tools_over_as_bash(repo, tmp_path):
    plugin = tmp_path / "plugin"
    hooks = plugin / "skills" / "core" / "hooks"
    hooks.mkdir(parents=True)
    (plugin / "hooks").symlink_to(ROOT / "hooks")
    seen = hooks / "mycelium-post-action.sh"
    seen.write_text("#!/bin/sh\ncat\n")
    seen.chmod(0o755)
    command = [str(ROOT / "hooks" / "mycelium-codex-dispatch.sh"), "mycelium-post-action.sh"]
    for name in ("exec_command", "apply_patch"):
        payload = {"cwd": str(repo), "tool_name": name, "tool_input": {"command": "a\nb"}}
        result = run(command, repo, payload, PLUGIN_ROOT=str(plugin))
        expected = "Bash" if name == "exec_command" else name
        assert json.loads(result.stdout) == {**payload, "tool_name": expected}
    for tool_input, script in (({"cmd": "python3 a.py"}, "python3 a.py"),
                               ({"command": ["bash", "-lc", "python3 a.py"]}, "python3 a.py"),
                               ({"command": ["python3", "my a.py"]}, "python3 'my a.py'")):
        payload = {"cwd": str(repo), "tool_name": "shell", "tool_input": tool_input}
        result = run(command, repo, payload, PLUGIN_ROOT=str(plugin))
        assert json.loads(result.stdout)["tool_input"]["command"] == script


def test_codex_lifecycle_hooks_match_every_shell_tool_name():
    hooks = json.loads((ROOT / "hooks" / "codex.json").read_text())["hooks"]
    for event in ("PreToolUse", "PostToolUse"):
        for entry in hooks[event]:
            names = set(entry["matcher"].split("|"))
            if "Bash" in names:
                assert {"exec_command", "shell_command", "shell"} <= names, entry


def test_transfer_reminder_asks_before_writing():
    text = (HOOKS / "mycelium-health.sh").read_text()
    line = next(line for line in text.splitlines() if "KNOWLEDGE TRANSFER DUE" in line)
    assert "Ask the user before" in line and "until the user confirms" in line
    assert "Dispatch" not in line
