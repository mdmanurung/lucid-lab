#!/usr/bin/env bash
# @@FILE@@: step @@NUM@@ of @@NAME@@, a wrapper around the @@SKILL@@ skill.
# Purpose: [One sentence: what the skill script computes in this analysis.]
# Run:     bash @@PATH@@   (from the analysis folder; add a Snakefile rule that calls it to run it with the steps)
# Inputs:  [each file the skill script reads, with the script that produced it, or [gap]]
# Outputs: @@DIR@@/ [each file the skill script writes; nothing outside this folder]
# Why:     the approval gate ignores a script that lives outside the repository (lucid-lab#5),
#          so the plan's Step column names this file and the skill script runs from inside it.
set -euo pipefail
cd "$(dirname "$0")/.."

# Parameters -------------------------------------------------------------------
# lucid-coder's folder ships the skill. Set LUCID_CODER_ROOT to override the install found at run time.
PLUGIN_ROOT="${LUCID_CODER_ROOT:-$(python3 - <<'EOF'
# The same search as lucid-lab's report/scripts/lucid_coder.py.
import glob, json, os, re
def holds_rules(path):
    return bool(path) and os.path.isfile(os.path.join(path, "scripts", "rules.js"))
def version(rules):
    return [int(n) for n in re.findall(r"\d+", os.path.basename(os.path.dirname(os.path.dirname(rules))))]
def from_claude(config):
    try:
        with open(os.path.join(config, "plugins", "installed_plugins.json")) as handle:
            plugins = json.load(handle)["plugins"]
        entries = [e for k, v in plugins.items() if k.split("@")[0] == "lucid-coder" for e in v]
        entries.sort(key=lambda e: (e.get("scope") == "user", str(e.get("lastUpdated", ""))), reverse=True)
        for e in entries:
            if holds_rules(e.get("installPath")):
                return e["installPath"]
    except Exception:
        pass
    direct = os.path.join(config, "plugins", "lucid-coder")
    if holds_rules(direct):
        return direct
    cached = glob.glob(os.path.join(config, "plugins", "cache", "lucid-coder", "lucid-coder", "*", "scripts", "rules.js"))
    return os.path.dirname(os.path.dirname(max(cached, key=version))) if cached else None
found = None
explicit = {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "ANTIGRAVITY_CONFIG_DIR", "GEMINI_CONFIG_DIR", "OPENCODE_CONFIG_DIR") if os.environ.get(k)}
if explicit:
    for k, v in explicit.items():
        if k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            found = from_claude(v)
        elif k == "ANTIGRAVITY_CONFIG_DIR":
            found = next((p for p in (os.path.join(v, "plugins", "lucid-coder"), os.path.join(v, "lucid-coder")) if holds_rules(p)), None)
        elif k == "GEMINI_CONFIG_DIR":
            found = next((p for p in (os.path.join(v, "config", "plugins", "lucid-coder"), os.path.join(v, "plugins", "lucid-coder")) if holds_rules(p)), None)
        else:
            found = next((p for p in (os.path.join(v, "plugins", "lucid-coder"), os.path.join(v, "lucid-coder")) if holds_rules(p)), None)
        if found:
            break
else:
    home = os.path.expanduser("~")
    for cand in (
        from_claude(os.path.join(home, ".claude")),
        os.path.join(home, ".gemini", "config", "plugins", "lucid-coder"),
        from_claude(os.path.join(home, ".codex")),
        os.path.join(home, ".config", "opencode", "plugins", "lucid-coder"),
        os.path.join(home, ".local", "share", "opencode", "plugins", "lucid-coder"),
    ):
        if holds_rules(cand):
            found = cand
            break
print(found or "")
EOF
)}"
SKILL_DIR="$PLUGIN_ROOT/skills/@@SKILL@@"
[ -n "$PLUGIN_ROOT" ] && [ -d "$SKILL_DIR" ] || { echo "@@SKILL@@ not found: set LUCID_CODER_ROOT to lucid-coder's folder" >&2; exit 1; }
OUT=@@DIR@@ # this step's folder; a rerun replaces it

# Run the skill script ---------------------------------------------------------
@@SCRIPT_HINT@@
# The skill refuses an existing --outdir. Write to "$OUT.new" and replace $OUT only after the call succeeds:
#   rm -rf "${OUT:?}.new"
#   [interpreter] "$SKILL_DIR/scripts/[script]" [arguments] --outdir "$OUT.new"
#   rm -rf "${OUT:?}" && mv "$OUT.new" "$OUT"
echo "@@FILE@@ is not written yet: replace these lines with a call to a script under $SKILL_DIR/scripts/," >&2
echo "writing its results into $OUT/, then run: mkdir -p \"$OUT/logs\"" >&2
exit 1
