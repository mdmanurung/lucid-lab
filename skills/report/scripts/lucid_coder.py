"""The one finder for an installed lucid-coder, shared by new-analysis, report, verify, and hooks."""
import glob
import json
import os
import re


def _version(rules_js):
    name = os.path.basename(os.path.dirname(os.path.dirname(rules_js)))
    return [int(n) for n in re.findall(r"\d+", name)]


def holds_coder(path):
    return bool(path) and os.path.isfile(os.path.join(path, "scripts", "rules.js"))


def _from_claude_like(config_dir):
    if not config_dir:
        return None
    try:
        with open(os.path.join(config_dir, "plugins", "installed_plugins.json"), encoding="utf-8") as handle:
            plugins = json.load(handle)["plugins"]
        entries = [e for key, found in plugins.items() if key.split("@")[0] == "lucid-coder" for e in found]
        entries.sort(key=lambda e: (e.get("scope") == "user", str(e.get("lastUpdated", ""))), reverse=True)
        for entry in entries:
            path = entry.get("installPath")
            if holds_coder(path):
                return path
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    direct = os.path.join(config_dir, "plugins", "lucid-coder")
    if holds_coder(direct):
        return direct
    found = glob.glob(os.path.join(config_dir, "plugins", "cache", "lucid-coder", "lucid-coder", "*", "scripts", "rules.js"))
    return os.path.dirname(os.path.dirname(max(found, key=_version))) if found else None


def _from_flat_plugins(*plugins_dirs):
    for pdir in plugins_dirs:
        if not pdir:
            continue
        cand = os.path.join(pdir, "lucid-coder")
        if holds_coder(cand):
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
    """lucid-coder's plugin folder, or None.

    LL_LUCID_CODER_ROOT (tests only) names it directly, "" for none.
    LUCID_CODER_ROOT overrides discovery when it holds scripts/rules.js.
    When an explicit host config env var is set (CLAUDE_CONFIG_DIR, CODEX_HOME,
    ANTIGRAVITY_CONFIG_DIR, GEMINI_CONFIG_DIR, OPENCODE_CONFIG_DIR), only those
    configured locations are searched for test hermeticity. Otherwise, all four
    host locations under ~ are searched, preferring the active host first.
    """
    override = os.environ.get("LL_LUCID_CODER_ROOT")
    if override is not None:
        return override or None
    env_root = os.environ.get("LUCID_CODER_ROOT")
    if env_root:
        return env_root if holds_coder(env_root) else None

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
    host_Order = [active_host] + [h for h in ("claude", "antigravity", "codex", "opencode") if h != active_host]
    for h in host_Order:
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


def data_pointer():
    """Path to lucid-coder's learned-rules data folder from .lucid-coder-data, or None."""
    candidates = []
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        candidates.append(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".lucid-coder-data"))
    else:
        home = os.path.expanduser("~")
        candidates.extend([
            os.path.join(home, ".claude", ".lucid-coder-data"),
            os.path.join(home, ".gemini", "antigravity-cli", ".lucid-coder-data"),
            os.path.join(home, ".gemini", ".lucid-coder-data"),
            os.path.join(home, ".codex", ".lucid-coder-data"),
        ])
    for pointer in candidates:
        try:
            with open(pointer, encoding="utf-8") as handle:
                data = handle.read().strip()
            if data:
                return data
        except OSError:
            continue
    return None


def rules_env():
    """Environment dict for running lucid-coder's rules.js with CLAUDE_PLUGIN_DATA resolved."""
    env = dict(os.environ)
    env.pop("CLAUDE_PLUGIN_DATA", None)
    data = data_pointer()
    if data:
        env["CLAUDE_PLUGIN_DATA"] = data
    return env
