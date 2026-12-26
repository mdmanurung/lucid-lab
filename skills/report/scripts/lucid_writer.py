"""The one finder for an installed lucid-writer, shared by hooks and manuscript/report tools."""
import glob
import json
import os
import re


def _version(lint_py):
    # .../cache/lucid-writer/lucid-writer/<version>/skills/lucid-writer/scripts/lint.py
    parts = os.path.normpath(lint_py).split(os.sep)
    if len(parts) >= 5:
        return [int(n) for n in re.findall(r"\d+", parts[-5])]
    return [0]


def holds_writer(path):
    return (
        bool(path)
        and os.path.isfile(os.path.join(path, "skills", "lucid-writer", "SKILL.md"))
        and os.path.isfile(os.path.join(path, "skills", "lucid-writer", "scripts", "lint.py"))
    )


def _from_claude_like(config_dir):
    if not config_dir:
        return None
    try:
        with open(os.path.join(config_dir, "plugins", "installed_plugins.json"), encoding="utf-8") as handle:
            plugins = json.load(handle)["plugins"]
        entries = [e for key, found in plugins.items() if key.split("@")[0] == "lucid-writer" for e in found]
        entries.sort(key=lambda e: (e.get("scope") == "user", str(e.get("lastUpdated", ""))), reverse=True)
        for entry in entries:
            path = entry.get("installPath")
            if holds_writer(path):
                return path
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    direct = os.path.join(config_dir, "plugins", "lucid-writer")
    if holds_writer(direct):
        return direct
    found = glob.glob(
        os.path.join(config_dir, "plugins", "cache", "lucid-writer", "lucid-writer", "*", "skills", "lucid-writer", "scripts", "lint.py")
    )
    if not found:
        return None
    best = max(found, key=_version)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(best))))


def _from_flat_plugins(*plugins_dirs):
    for pdir in plugins_dirs:
        if not pdir:
            continue
        cand = os.path.join(pdir, "lucid-writer")
        if holds_writer(cand):
            return cand
    return None


def _infer_host(host):
    if host:
        h = host.lower()
        if "antigravity" in h:
            return "antigravity"
        if "codex" in h:
            return "codex"
        if "opencode" in h:
            return "opencode"
        if "claude" in h:
            return "claude"
    if os.environ.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "antigravity"
    if os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_CONFIG_DIR"):
        return "claude"
    return "claude"


def root(host=None):
    """lucid-writer's plugin folder, or None.

    LL_LUCID_WRITER_ROOT (tests only) names it directly, "" for none.
    LUCID_WRITER overrides discovery when it holds skills/lucid-writer/SKILL.md and lint.py.
    When an explicit host config env var is set (CLAUDE_CONFIG_DIR, CODEX_HOME,
    ANTIGRAVITY_CONFIG_DIR, GEMINI_CONFIG_DIR, OPENCODE_CONFIG_DIR), only those
    configured locations are searched for test hermeticity. Otherwise, all four
    host locations under ~ are searched, preferring the active host first.
    """
    override = os.environ.get("LL_LUCID_WRITER_ROOT")
    if override is not None:
        return override or None
    env_root = os.environ.get("LUCID_WRITER")
    if env_root:
        return env_root if holds_writer(env_root) else None

    explicit_vars = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ANTIGRAVITY_CONFIG_DIR", "GEMINI_CONFIG_DIR", "OPENCODE_CONFIG_DIR")
    active_env = {k: os.environ.get(k) for k in explicit_vars if os.environ.get(k)}
    active_host = _infer_host(host)

    if active_env:
        order = {
            "claude": ("CLAUDE_CONFIG_DIR",),
            "codex": ("CODEX_HOME",),
            "antigravity": ("ANTIGRAVITY_CONFIG_DIR", "GEMINI_CONFIG_DIR"),
            "opencode": ("OPENCODE_CONFIG_DIR",),
        }.get(active_host, ()) + explicit_vars
        seen = set()
        for key in order:
            if key in seen or key not in active_env:
                continue
            seen.add(key)
            val = active_env[key]
            if key in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
                found = _from_claude_like(val)
            elif key == "ANTIGRAVITY_CONFIG_DIR":
                found = _from_flat_plugins(os.path.join(val, "plugins"), val)
            elif key == "GEMINI_CONFIG_DIR":
                found = _from_flat_plugins(os.path.join(val, "config", "plugins"), os.path.join(val, "plugins"))
            else:
                found = _from_flat_plugins(os.path.join(val, "plugins"), val)
            if found:
                return found
        return None

    home = os.path.expanduser("~")
    host_order = [active_host] + [h for h in ("claude", "antigravity", "codex", "opencode") if h != active_host]
    for h in host_order:
        if h == "claude":
            found = _from_claude_like(os.path.join(home, ".claude"))
        elif h == "antigravity":
            found = _from_flat_plugins(os.path.join(home, ".gemini", "config", "plugins"))
        elif h == "codex":
            found = _from_claude_like(os.path.join(home, ".codex"))
        else:
            found = _from_flat_plugins(
                os.path.join(home, ".config", "opencode", "plugins"),
                os.path.join(home, ".local", "share", "opencode", "plugins"),
            )
        if found:
            return found
    return None


def script_path(name, host=None):
    """Path to <writer_root>/skills/lucid-writer/scripts/<name>, or None."""
    base = root(host=host)
    if not base:
        return None
    cand = os.path.join(base, "skills", "lucid-writer", "scripts", name)
    return cand if os.path.isfile(cand) else None


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Locate an installed lucid-writer plugin.")
    parser.add_argument("--host", default=None, help="Preferred host (claude, antigravity, codex, opencode)")
    args = parser.parse_args()
    found = root(host=args.host)
    if found:
        print(found)
        raise SystemExit(0)
    raise SystemExit(1)
