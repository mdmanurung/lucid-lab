"""The one finder for an installed lucid-coder, shared by new-analysis, report and verify."""
import glob
import json
import os
import re


def _version(rules_js):
    name = os.path.basename(os.path.dirname(os.path.dirname(rules_js)))
    return [int(n) for n in re.findall(r"\d+", name)]


def root():
    """lucid-coder's plugin folder, or None. LL_LUCID_CODER_ROOT (tests only) names it directly, "" for none;
    otherwise installed_plugins.json lists it (the user-scope entry first, then the newest), else the
    highest version in the plugin cache."""
    override = os.environ.get("LL_LUCID_CODER_ROOT")
    if override is not None:
        return override or None
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    try:
        with open(os.path.join(config, "plugins", "installed_plugins.json"), encoding="utf-8") as handle:
            plugins = json.load(handle)["plugins"]
        entries = [e for key, found in plugins.items() if key.split("@")[0] == "lucid-coder" for e in found]
        entries.sort(key=lambda e: (e.get("scope") == "user", str(e.get("lastUpdated", ""))), reverse=True)
        for entry in entries:
            path = entry.get("installPath")
            if path and os.path.isfile(os.path.join(path, "scripts", "rules.js")):
                return path
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    found = glob.glob(os.path.join(config, "plugins", "cache", "lucid-coder", "lucid-coder", "*", "scripts", "rules.js"))
    return os.path.dirname(os.path.dirname(max(found, key=_version))) if found else None
