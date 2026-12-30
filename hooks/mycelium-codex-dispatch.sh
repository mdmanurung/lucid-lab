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
# Line 1 is the session cwd, line 2 is session_id (or thread_id), line 3 is the
# rewritten payload (only when a Codex shell tool was renamed to Bash), and the
# sentinel line prevents command substitution from stripping trailing blanks.
PARSED=$(printf '%s' "$INPUT" | sh "$ROOT/hooks/llpy" --hook -c '
import json, os, shlex, sys
try:
    value = json.load(sys.stdin)
    cwd = value.get("cwd")
    print(cwd.replace("\r", "").replace("\n", "") if isinstance(cwd, str) else "")
    sid = value.get("session_id") or value.get("thread_id") or ""
    print(sid.replace("\r", "").replace("\n", "") if isinstance(sid, str) else "")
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
    print("__MYCELIUM_PARSE_END__")
except Exception:
    pass
' 2>/dev/null || true)
SESSION_CWD=""
SESSION_ID=""
REWRITTEN=""
if [[ -n "$PARSED" ]]; then
  {
    IFS= read -r SESSION_CWD || true
    IFS= read -r SESSION_ID || true
    IFS= read -r REWRITTEN || true
  } <<< "$PARSED"
fi
if [[ -n "$REWRITTEN" && "$REWRITTEN" != "__MYCELIUM_PARSE_END__" ]]; then
  INPUT="$REWRITTEN"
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

# Stay silent under Lucid Lab ungated mode (`mode explore` or legacy `gate off`).
# Fast-stat guard skips Python completely when no mode/off/worktree marker exists.
if [[ -d "$REPO_ROOT/.lucid-lab/mode" || -f "$REPO_ROOT/.lucid-lab/off.json" || -f "$REPO_ROOT/.git" ]]; then
  UNGATED=$(sh "$ROOT/hooks/llpy" --hook -c '
import sys
sys.path.insert(0, sys.argv[1])
import mode
print("1" if mode.is_ungated(sys.argv[2], sys.argv[3] or None, sys.argv[4] or None) else "0")
' "$ROOT/hooks" "$REPO_ROOT" "$SESSION_ID" "$SESSION_CWD" 2>/dev/null || true)
  if [[ "$UNGATED" == "1" ]]; then
    exit 0
  fi
fi

export MYCELIUM_HOOK_HOST=codex
export MYCELIUM_PLUGIN_ROOT="$ROOT"
cd "$REPO_ROOT"
printf '%s' "$INPUT" | "$SCRIPT"
