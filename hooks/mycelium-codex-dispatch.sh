#!/usr/bin/env bash
# Stable entrypoint for Mycelium's plugin-bundled Codex hooks.
#
# Codex supplies PLUGIN_ROOT for plugin hooks. Keeping that expansion in the
# bundled hook definition avoids embedding a versioned plugin-cache path into
# every initialized repository. The dispatcher also keeps globally enabled
# plugin hooks silent outside Mycelium repositories.

set -euo pipefail

# Only hooks/codex.json runs this adapter: Claude Code's hooks/hooks.json holds
# the gate alone. So it must not test CLAUDE_PROJECT_DIR, which a Codex started
# under Claude Code inherits.

HOOK_NAME="${1:-}"
case "$HOOK_NAME" in
  mycelium-health.sh|mycelium-post-action.sh|mycelium-data-tracker.sh|mycelium-activity-tracker.sh|mycelium-io-observer.sh|mycelium-data-lineage-stop.sh|mycelium-stop-check.sh)
    ;;
  *)
    printf 'Unknown Mycelium Codex hook: %s\n' "$HOOK_NAME" >&2
    exit 64
    ;;
esac

ROOT="${PLUGIN_ROOT:-}"
if [[ -z "$ROOT" ]]; then
  ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fi
SCRIPT="$ROOT/skills/core/hooks/$HOOK_NAME"
if [[ ! -x "$SCRIPT" ]]; then
  printf 'Mycelium hook executable not found: %s\n' "$SCRIPT" >&2
  exit 127
fi

INPUT=$(cat)
# Line 1 is the session cwd. The rest is the payload with any Codex shell tool
# renamed to Bash, the only name the shared hooks know; empty when unchanged.
PARSED=$(printf '%s' "$INPUT" | sh "$ROOT/hooks/llpy" --hook -c '
import json, os, shlex, sys
try:
    value = json.load(sys.stdin)
    print(value.get("cwd") or "")
    if value.get("tool_name") in ("exec_command", "shell_command", "shell"):
        value["tool_name"] = "Bash"
        # The shared hooks read tool_input.command, a string: map `cmd` and argv lists, as runtime.py does.
        data = value.get("tool_input")
        if isinstance(data, dict):
            command = data.get("cmd", data.get("command", ""))
            if isinstance(command, list):
                words = [str(word) for word in command]
                # `bash -lc SCRIPT`: the lifecycle detectors read the script, not the wrapper.
                if len(words) == 3 and os.path.basename(words[0]) in ("bash", "sh", "zsh") and words[1] in ("-c", "-lc"):
                    command = words[2]
                else:
                    command = " ".join(shlex.quote(word) for word in words)
            value["tool_input"] = dict(data, command=command)
        print(json.dumps(value))
except Exception:
    pass
' 2>/dev/null || true)
SESSION_CWD=${PARSED%%$'\n'*}
if [[ "$PARSED" == *$'\n'* ]]; then
  INPUT=${PARSED#*$'\n'}
fi
if [[ -z "$SESSION_CWD" || ! -d "$SESSION_CWD" ]]; then
  SESSION_CWD=$(pwd)
fi

REPO_ROOT=$(git -C "$SESSION_CWD" rev-parse --show-toplevel 2>/dev/null || true)
if [[ -n "$REPO_ROOT" && -L "$REPO_ROOT/.living" && -d "$REPO_ROOT/.living" \
  && "$HOOK_NAME" == mycelium-health.sh ]]; then
  # The opt-in itself is a symlink to a directory: refuse as before (nothing
  # behind it is read or written), but say why at session start instead of
  # going silent. A dangling or non-directory link is not an opt-in at all,
  # so the plugin stays silent there as it does outside Mycelium repos.
  REASON='.living is itself a symlink. Mycelium does not keep lifecycle state in a tree that holds symlinks, so session tracking is off until it is removed or moved out of .living/.'
  printf 'Mycelium: lifecycle tracking is off: %s\n' "$REASON" >&2
  printf '{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "MYCELIUM WARNING: Session lifecycle tracking is off for this session: %s"}}\n' "$REASON"
  exit 0
fi
if [[ -z "$REPO_ROOT" || -L "$REPO_ROOT/.living" || ! -d "$REPO_ROOT/.living" ]]; then
  exit 0
fi

export MYCELIUM_HOOK_HOST=codex
export MYCELIUM_PLUGIN_ROOT="$ROOT"
cd "$REPO_ROOT"
printf '%s' "$INPUT" | "$SCRIPT"
