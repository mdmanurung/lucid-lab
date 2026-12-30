#!/usr/bin/env python3
"""Gated /goal contract bridge and bounded Stop continuation for Antigravity.

Stores contract state in .lucid-lab/goal/<session>.json with `"mode": "gated"` so
legacy Claude Code goal-pause files (without `"mode"`) remain untouched. Zero new
keys are added to .lucid-lab/gate.json.

CLI (via `hooks/ll goal`):
  hooks/goal_bridge.py start --plan <8-hex> [options]
  hooks/goal_bridge.py status [--session ID]
  hooks/goal_bridge.py check [--session ID]
  hooks/goal_bridge.py pause --reason TEXT [--session ID]
  hooks/goal_bridge.py resume [--session ID]
  hooks/goal_bridge.py clear [--session ID]
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import exitrule  # noqa: E402
import gate  # noqa: E402
import loop_guard  # noqa: E402
import resume_run  # noqa: E402
import shellwords  # noqa: E402
import stateio  # noqa: E402
import watchdog  # noqa: E402

SCHEMA_VERSION = 1
MODE_GATED = "gated"
DEFAULT_MAX_ITERATIONS = 8
MAX_GOAL_ITERATIONS_CAP = 20
DEFAULT_MAX_CONT_PER_TURN = 3
MAX_CONT_PER_TURN_CAP = 5
STALL_THRESHOLD = 2
GOAL_STOP_BUDGET = 4.0
SQUEUE_TIMEOUT = 2.0
OVERWRITE_SUFFIX_RE = re.compile(r"\s*\(overwrite\)\s*$", re.I)
HUMAN_GATE_RE = re.compile(
    r"^[\s>*_`]*Human gate[\s*_`]*:[\s*_`]*(UNPLANNED_CHOICE|IMPACTFUL_CHOICE|DECISION_REQUIRED)\b[^\n]*",
    re.IGNORECASE | re.MULTILINE,
)
RECIPE_ROW_RE = re.compile(
    r"^\|\s*`?(L[1-4]\.\d+)`?\s*\|.*\|\s*`?(pass|fail|gap)`?\s*\|\s*$",
    re.IGNORECASE,
)
OUTPUTS_LINE_RE = re.compile(r"^\s*(?:\*\*Outputs:\*\*|Outputs:)\s*(.+)$", re.IGNORECASE | re.MULTILINE)
READ_ONLY_EXES = frozenset({
    "ls", "cat", "head", "tail", "grep", "rg", "wc", "pwd", "echo", "squeue", "sacct", "stat",
})
READ_ONLY_GIT_SUBS = frozenset({"status", "log", "diff", "show"})
ALLOWED_PAUSED_OPS = frozenset({";", "|", "||", "&&", "|&"})
SYSTEM_BIN_PREFIXES = ("/bin/", "/usr/bin/")
FORBIDDEN_GIT_ARG_PREFIXES = ("--output", "--exec", "--ext-diff", "--textconv")
NON_EXEC_HEADS = shellwords.NON_EXEC | frozenset({
    "cd", "pushd", "popd", "pwd", "exit", "return", "shift", "umask", "ulimit", "wait", ":",
    "ll",
})
BASH_TOOL_NAMES = frozenset({"run_command", "Bash", "Monitor", "shell", "exec_command", "shell_command"})
READ_TOOL_NAMES = frozenset({"read_file", "view_file", "Read"})
EDIT_TOOL_NAMES = frozenset({
    "write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content",
    "Write", "Edit", "MultiEdit", "NotebookEdit", "write", "edit",
})
PATCH_OR_DELEGATE_TOOL_NAMES = frozenset({
    "apply_patch", "patch", "swarm", "run_workflow", "invoke_subagent", "Agent", "Task",
})
GOAL_START_RE = re.compile(
    r"(?:^|[\s/\"'])ll[\"']?\s+goal\s+start\b|goal_bridge\.py[\"']?\s+start\b"
)
GOAL_CLEAR_RE = re.compile(r"^\s*(?:/goal\s+clear|ll\s+goal\s+clear)\s*$", re.IGNORECASE)
PLAN_HASH_IN_CARD_RE = re.compile(r"\b([0-9a-f]{8})\b")
FILE_REL_RE = re.compile(r"([A-Za-z0-9_./-]+\.(?:py|R|r|qmd|Rmd|ipynb|tsv|csv|json|yaml|yml|md))")


safe_session = stateio.safe_session


def _goal_dir(root):
    return os.path.join(root, ".lucid-lab", "goal")


def goal_path(root, session_id):
    return os.path.join(_goal_dir(root), safe_session(session_id) + ".json")


def load_goal(root, session_id):
    if not root or not session_id:
        return None
    rec = gate.read_json(goal_path(root, session_id), None)
    if isinstance(rec, dict) and rec.get("mode") == MODE_GATED:
        return rec
    return None


def save_goal(root, session_id, rec):
    os.makedirs(_goal_dir(root), exist_ok=True)
    rec["schema_version"] = SCHEMA_VERSION
    rec["mode"] = MODE_GATED
    rec["updated_at"] = time.time()
    stateio.atomic(goal_path(root, session_id), json.dumps(rec, indent=2, sort_keys=True) + "\n")


def drop_goal(root, session_id):
    path = goal_path(root, session_id)
    try:
        if os.path.isfile(path):
            os.remove(path)
            return True
    except OSError:
        pass
    return False


def _resolve_session(explicit=None):
    return (
        explicit
        or os.environ.get("ANTIGRAVITY_CONVERSATION_ID")
        or os.environ.get("CLAUDE_CODE_SESSION_ID")
        or "pending"
    )


def _find_project_root(cwd):
    path = os.path.abspath(cwd or ".")
    while True:
        if os.path.isfile(os.path.join(path, ".lucid-lab", "gate.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return os.path.abspath(cwd or ".")
        path = parent


def _approval_path(root, plan_hash):
    return os.path.join(root, ".lucid-lab", "approvals", "{}.json".format(plan_hash))


def _outputs_from_plan_text(text):
    if not isinstance(text, str):
        return []
    match = OUTPUTS_LINE_RE.search(text)
    if not match:
        return []
    raw = match.group(1).strip()
    if raw.lower() in ("none", "none.", "n/a"):
        return []
    out = []
    for part in raw.split(","):
        cleaned = OVERWRITE_SUFFIX_RE.sub("", part.strip()).strip("` ")
        if cleaned and cleaned not in out:
            out.append(cleaned)
    return out


def _discover_recipe_path(root, analysis_path):
    if not analysis_path:
        return None
    for rel in (
        os.path.join(analysis_path, "plans", "validation_recipe.md"),
        os.path.join(analysis_path, "validation_recipe.md"),
    ):
        if os.path.isfile(os.path.join(root, rel)):
            return rel
    return None


def _default_goal_record(
    owner,
    plan_hash=None,
    analysis_path=None,
    target_outputs=None,
    validation_recipe_path=None,
    required_layers=None,
    required_checks=None,
    require_scilintr_clean=True,
    require_loop_guard_clean=True,
    max_iterations=DEFAULT_MAX_ITERATIONS,
    max_continuations_per_turn=DEFAULT_MAX_CONT_PER_TURN,
    auto_handoff=True,
    slurm_watch=None,
    state="active",
    synthetic_pause=False,
):
    now = time.time()
    max_it = max(1, min(int(max_iterations), MAX_GOAL_ITERATIONS_CAP))
    max_ct = max(1, min(int(max_continuations_per_turn), MAX_CONT_PER_TURN_CAP))
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": MODE_GATED,
        "state": state,
        "synthetic_pause": bool(synthetic_pause),
        "owner": owner,
        "plan_hash": plan_hash,
        "analysis_path": analysis_path,
        "target_outputs": list(target_outputs or []),
        "validation_recipe_path": validation_recipe_path,
        "required_layers": list(required_layers or ["L1"]),
        "required_checks": list(required_checks or []),
        "require_scilintr_clean": bool(require_scilintr_clean),
        "require_loop_guard_clean": bool(require_loop_guard_clean),
        "max_iterations": max_it,
        "iterations_used": 0,
        "max_continuations_per_turn": max_ct,
        "stop_hook_continuations_this_turn": 0,
        "last_blocker_fp": None,
        "consecutive_same_fingerprint": 0,
        "sticky_companion_blockers": {},
        "auto_handoff": bool(auto_handoff),
        "handoff_attempts": 0,
        "finish_reason": None,
        "block_reason": None,
        "pause_reason": None,
        "paused_plan_hash": None,
        "paused_at_user_step": None,
        "paused_at_planner_step": None,
        "slurm_watch": dict(slurm_watch or {
            "enabled": False,
            "job_ids": [],
            "cron": "*/10 * * * *",
            "max_running_jobs": 10,
        }),
        "created_at": now,
        "updated_at": now,
        "finished_at": None,
    }


def detect_human_gate(planner_text):
    """Return (kind, line_text) if `planner_text` ends on a human gate, else (None, None)."""
    if not isinstance(planner_text, str) or not planner_text.strip():
        return None, None
    plan_matches = list(gate.PLAN_STATUS.finditer(planner_text))
    if plan_matches:
        last = plan_matches[-1]
        return last.group(1).upper(), last.group(0).strip()
    hg_matches = list(HUMAN_GATE_RE.finditer(planner_text))
    if hg_matches:
        last = hg_matches[-1]
        return last.group(1).upper(), last.group(0).strip()
    return None, None


def _extract_pending_hash(root, cid):
    if not root or not cid:
        return None
    pending_file = os.path.join(root, ".lucid-lab", "pending", gate.safe_session(cid) + ".json")
    entries = gate.read_json(pending_file, None)
    if not isinstance(entries, list):
        return None
    candidates = [e for e in entries if isinstance(e, dict) and isinstance(e.get("hash"), str)]
    if not candidates:
        return None
    candidates.sort(key=lambda e: e.get("ts", 0))
    return candidates[-1]["hash"]


def pause_at_gate(gate_root, cid, kind, label="", plan_hash=None, user_step=None, planner_step=None):
    """Record paused_at_gate state for `cid`. Creates a synthetic pause record if no /goal contract exists."""
    if not gate_root or not cid:
        return None
    rec = load_goal(gate_root, cid)
    if rec is None:
        rec = _default_goal_record(
            owner=cid,
            state="paused_at_gate",
            auto_handoff=False,
            synthetic_pause=True,
        )
    rec["state"] = "paused_at_gate"
    rec["pause_reason"] = kind
    if plan_hash is None and kind in ("READY", "READY_WITH_ASSUMPTIONS"):
        plan_hash = _extract_pending_hash(gate_root, cid)
    rec["paused_plan_hash"] = plan_hash
    rec["paused_at_user_step"] = user_step
    rec["paused_at_planner_step"] = planner_step
    rec["stop_hook_continuations_this_turn"] = 0
    rec["pause_label"] = (label or "")[:200]
    save_goal(gate_root, cid, rec)
    return rec


def session_summary(gate_root, cid):
    """Return an advisory one-line summary for SessionStart, or None."""
    rec = load_goal(gate_root, cid)
    if not rec:
        return None
    state = rec.get("state")
    if rec.get("synthetic_pause"):
        if state != "paused_at_gate":
            return None
        reason = rec.get("pause_reason") or "HUMAN_GATE"
        return "lucid-lab goal bridge: state=paused_at_gate · gate={}.".format(reason)
    if state in ("done", "blocked"):
        return None
    return (
        "lucid-lab goal bridge: state={} · plan={} · iterations={}/{}."
        .format(state, rec.get("plan_hash") or "none", rec.get("iterations_used", 0), rec.get("max_iterations", DEFAULT_MAX_ITERATIONS))
    )


def reset_turn_counter(gate_root, cid):
    rec = load_goal(gate_root, cid)
    if not rec:
        return
    if rec.get("stop_hook_continuations_this_turn", 0) != 0:
        rec["stop_hook_continuations_this_turn"] = 0
        save_goal(gate_root, cid, rec)


def pre_invocation_lock_message(gate_root, cid, has_new_user_step, user_step=None):
    """Return pause notice string if `cid` is locked at a human gate without new user input."""
    rec = load_goal(gate_root, cid)
    if not rec or rec.get("state") != "paused_at_gate":
        return None
    paused_planner = rec.get("paused_at_planner_step")
    paused_user = rec.get("paused_at_user_step")
    same_or_older_step = (
        user_step is not None
        and (
            (paused_planner is not None and user_step <= paused_planner)
            or (paused_user is not None and user_step == paused_user)
        )
    )
    if has_new_user_step and not same_or_older_step:
        return None
    reason = rec.get("pause_reason") or "HUMAN_GATE"
    plan_hint = " ({})".format(rec["paused_plan_hash"]) if rec.get("paused_plan_hash") else ""
    return (
        "lucid-lab goal bridge: paused at human gate {}{}. "
        "Send a reply (or `approve` for a ready plan) to continue."
    ).format(reason, plan_hint)


def on_pre_invocation_after_prompt(gate_root, cid, prompt_text, user_step=None):
    """Update paused_at_gate state after a genuine USER_EXPLICIT prompt ran through the gate."""
    rec = load_goal(gate_root, cid)
    if not rec:
        return
    text = (prompt_text or "").strip()
    if gate.GATE_TOGGLE.match(text) and text.lower().startswith("gate off"):
        drop_goal(gate_root, cid)
        return
    if GOAL_CLEAR_RE.match(text):
        drop_goal(gate_root, cid)
        return
    if rec.get("state") != "paused_at_gate":
        if rec.get("synthetic_pause"):
            drop_goal(gate_root, cid)
        return

    reason = rec.get("pause_reason") or ""
    if rec.get("synthetic_pause"):
        if text or reason in ("READY", "READY_WITH_ASSUMPTIONS"):
            drop_goal(gate_root, cid)
        return

    paused_hash = rec.get("paused_plan_hash")
    if reason in ("READY", "READY_WITH_ASSUMPTIONS"):
        m = gate.APPROVE.match(text)
        if m:
            approved_hash = m.group(1) or paused_hash
            is_approved = bool(approved_hash and os.path.isfile(_approval_path(gate_root, approved_hash)))
            if not is_approved:
                policy = gate.load_config(gate_root)
                active = gate.active_approvals(gate_root, policy, session_id=cid) or []
                if active:
                    first = active[-1]
                    approved_hash = first.get("hash") or first.get("plan_hash") or approved_hash
                    is_approved = bool(approved_hash)
            if is_approved:
                rec["state"] = "active"
                if approved_hash:
                    rec["plan_hash"] = approved_hash
                rec["pause_reason"] = None
                rec["paused_plan_hash"] = None
                rec["paused_at_user_step"] = user_step
                rec["stop_hook_continuations_this_turn"] = 0
                rec["consecutive_same_fingerprint"] = 0
                save_goal(gate_root, cid, rec)
                return
        rec["state"] = "awaiting_approval"
        rec["paused_at_user_step"] = user_step
        save_goal(gate_root, cid, rec)
        return

    # DECISION_REQUIRED, UNPLANNED_CHOICE, IMPACTFUL_CHOICE: any genuine human answer resumes.
    if text:
        rec["state"] = "active"
        rec["pause_reason"] = None
        rec["paused_plan_hash"] = None
        rec["paused_at_user_step"] = user_step
        rec["stop_hook_continuations_this_turn"] = 0
        rec["consecutive_same_fingerprint"] = 0
        save_goal(gate_root, cid, rec)


def _safe_ll_tail(tail, allow_words=(), allow_host=False):
    """Allow only read-only CLI flags after an approved read-only `ll` subcommand."""
    i = 0
    while i < len(tail):
        tok = tail[i]
        if tok == "--json" or tok in allow_words:
            i += 1
        elif tok == "--session":
            if i + 1 >= len(tail) or not tail[i + 1]:
                return False
            i += 2
        elif tok.startswith("--session=") and len(tok) > len("--session="):
            i += 1
        elif allow_host and tok == "--host":
            if i + 1 >= len(tail) or not tail[i + 1]:
                return False
            i += 2
        elif allow_host and tok.startswith("--host=") and len(tok) > len("--host="):
            i += 1
        else:
            return False
    return True


def _is_paused_read_only_segment(seg):
    """True only if a single shell segment is strictly read-only while paused_at_gate."""
    if not seg:
        return False
    head = seg[0]
    if not head or shellwords.is_assignment(head):
        return False

    # 1. Read-only inspection utilities (never `tee`, never local `./<exe>` shims).
    is_ro_exe = head in READ_ONLY_EXES or any(
        head == prefix + exe for prefix in SYSTEM_BIN_PREFIXES for exe in READ_ONLY_EXES
    )
    if is_ro_exe:
        if os.path.basename(head) == "rg":
            for arg in seg[1:]:
                if arg == "--pre" or arg.startswith("--pre="):
                    return False
        return True

    # 2. Read-only `git` subcommands after safe `-C DIR` / `--no-pager`, forbidding `-c`/`--exec`.
    if head in ("git", "/bin/git", "/usr/bin/git"):
        i = 1
        while i < len(seg) and seg[i].startswith("-"):
            opt = seg[i]
            if opt == "-C":
                if i + 1 >= len(seg) or not seg[i + 1]:
                    return False
                i += 2
            elif opt.startswith("-C") and len(opt) > 2:
                i += 1
            elif opt == "--no-pager":
                i += 1
            else:
                return False
        if i >= len(seg) or seg[i] not in READ_ONLY_GIT_SUBS:
            return False
        for arg in seg[i + 1:]:
            if any(arg == p or arg.startswith(p + "=") for p in FORBIDDEN_GIT_ARG_PREFIXES):
                return False
        return True

    # 3. Strictly read-only `ll` status/preview commands (never `goal clear`, `goal resume`, `handoff arm`).
    if head == "ll" or head == "hooks/ll" or head.endswith("/hooks/ll"):
        rest = seg[1:]
        if rest[:2] == ["goal", "status"]:
            return _safe_ll_tail(rest[2:])
        if rest[:2] == ["handoff", "status"]:
            return _safe_ll_tail(rest[2:])
        if rest[:1] == ["where"]:
            return _safe_ll_tail(rest[1:], allow_words=("short", "all", "--short", "--all"))
        if rest[:2] in (["mode", "status"], ["mode", "preview"]):
            return _safe_ll_tail(rest[2:], allow_host=True)
        return False

    return False


def _is_paused_read_only_command(cmd):
    """Parse `cmd` via `shellwords` and allow ONLY strictly read-only, injection-free commands."""
    if not isinstance(cmd, str) or not cmd.strip() or "\x00" in cmd:
        return False
    bodies = []
    ops = []
    try:
        tokens = shellwords.tokenize(cmd, bodies=bodies, operators=ops)
    except Exception:
        return False
    if not tokens:
        return False
    for tok in tokens:
        if getattr(tok, "subs", None):
            return False
    for body in bodies:
        if getattr(body, "subs", None):
            return False

    # Validate every operator token and split quote-aware segments (operators are plain `str`, words are `Word`).
    segs = []
    current = []
    prev_op = None
    for tok in tokens:
        if not isinstance(tok, shellwords.Word):
            if tok not in ALLOWED_PAUSED_OPS:
                return False
            if tok != ";" and not current:
                return False
            if current:
                segs.append(current)
                current = []
            prev_op = tok
        else:
            current.append(str(tok))
            prev_op = None
    if current:
        segs.append(current)
    elif prev_op is not None and prev_op != ";":
        return False

    if not segs:
        return False
    # Cross-check with shellwords.segments so empty/malformed parses always fail closed.
    try:
        if not list(shellwords.segments(cmd)):
            return False
    except Exception:
        return False
    return all(_is_paused_read_only_segment(seg) for seg in segs)


def _extract_tool_info(payload):
    """Return (tool_name, args, is_canonical) across canonical normalized and Antigravity payloads."""
    if not isinstance(payload, dict):
        return "", {}, False
    if isinstance(payload.get("tool_name"), str) and payload.get("tool_name"):
        args = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        if not args and isinstance(payload.get("toolCall"), dict):
            raw_args = payload["toolCall"].get("args")
            if isinstance(raw_args, dict):
                args = raw_args
        return payload["tool_name"], args, True
    call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = call.get("name") or ""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    return tool_name, args, False


def _extract_tool_command(payload):
    """Return (is_bash, cmd, cwd) from either canonical normalized or Antigravity payload."""
    if not isinstance(payload, dict):
        return False, "", None
    tool_name, args, _is_canonical = _extract_tool_info(payload)
    base = tool_name.split("__")[-1].split(".")[-1] if isinstance(tool_name, str) else ""
    cwd = payload.get("cwd")
    if base not in BASH_TOOL_NAMES:
        return False, "", cwd
    if "CommandLine" in args:
        cmd = args.get("CommandLine")
    elif "command" in args:
        cmd = args.get("command")
    else:
        cmd = args.get("cmd", "")
    if isinstance(args.get("Cwd"), str) and args["Cwd"]:
        cwd = args["Cwd"]
    if isinstance(cmd, list):
        cmd = " ".join(shlex.quote(str(w)) for w in cmd)
    return True, (cmd if isinstance(cmd, str) else ""), cwd


def _deny_tool_reply(reason, canonical):
    if canonical:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    return {"decision": "deny", "reason": reason}


def check_tool(payload, gate_root, cid=None, canonical=None):
    """PreToolUse safety belt: deny gated/mutating tools while paused_at_gate across all 4 hosts."""
    if not gate_root or not isinstance(payload, dict):
        return None
    if cid is None:
        cid = payload.get("session_id") or payload.get("conversationId")
    rec = load_goal(gate_root, cid)
    if not rec or rec.get("state") != "paused_at_gate":
        return None

    tool_name, args, is_canonical = _extract_tool_info(payload)
    use_canonical = is_canonical if canonical is None else bool(canonical)
    base_name = tool_name.split("__")[-1].split(".")[-1] if isinstance(tool_name, str) else ""
    pause_reason = rec.get("pause_reason") or "HUMAN_GATE"

    if tool_name in READ_TOOL_NAMES or base_name in READ_TOOL_NAMES:
        return None
    if tool_name in BASH_TOOL_NAMES or base_name in BASH_TOOL_NAMES:
        if "CommandLine" in args:
            cmd = args.get("CommandLine")
        elif "command" in args:
            cmd = args.get("command")
        else:
            cmd = args.get("cmd", "")
        if isinstance(cmd, list):
            cmd = " ".join(shlex.quote(str(w)) for w in cmd)
        if _is_paused_read_only_command(cmd):
            return None
        reason = (
            "lucid-lab goal bridge: paused at human gate ({}). "
            "Waiting for user input/approval before running commands."
        ).format(pause_reason)
        return _deny_tool_reply(reason, use_canonical)
    if tool_name in EDIT_TOOL_NAMES or base_name in EDIT_TOOL_NAMES:
        target = (
            args.get("Path")
            or args.get("TargetFile")
            or args.get("file_path")
            or args.get("filePath")
            or args.get("notebook_path")
            or args.get("path")
            or ""
        )
        if isinstance(target, str) and target and not target.endswith("/") and os.path.basename(target) == "HANDOFF.md":
            return None
        reason = (
            "lucid-lab goal bridge: paused at human gate ({}). "
            "Waiting for user input/approval before editing files."
        ).format(pause_reason)
        return _deny_tool_reply(reason, use_canonical)
    if tool_name in PATCH_OR_DELEGATE_TOOL_NAMES or base_name in PATCH_OR_DELEGATE_TOOL_NAMES:
        reason = (
            "lucid-lab goal bridge: paused at human gate ({}). "
            "Waiting for user input/approval before delegating or patching."
        ).format(pause_reason)
        return _deny_tool_reply(reason, use_canonical)
    return None


def _is_expanded_wrapper(words):
    """True when `loop_guard.simple_commands` already yielded the inner commands of this outer wrapper."""
    if not words:
        return True
    head = os.path.basename(words[0])
    if head == "eval":
        return True
    if head in shellwords.SHELLS:
        for i, w in enumerate(words[1:], 1):
            if shellwords.SHELL_C.match(w) and i + 1 < len(words):
                return True
            if w in ("<<", "<<-"):
                return True
    if head in shellwords.CONTAINERS:
        for w in words[1:]:
            base = os.path.basename(w)
            if base == "git" or shellwords.RUNNERS.match(base):
                return True
    return False


def _executable_segments(cmd, cwd):
    """Yield executable command word lists from `cmd`, skipping `NON_EXEC_HEADS` and expanded wrappers."""
    for words, _folder, _env in loop_guard.simple_commands(cmd, cwd):
        if not words or _is_expanded_wrapper(words):
            continue
        head = os.path.basename(words[0])
        if head in NON_EXEC_HEADS:
            continue
        yield words


def bind_pending_owner(gate_root, cid, payload):
    """Bind `owner = cid` for a pending `/goal start` record after the command runs. Returns True if bound."""
    if not gate_root or not cid or not isinstance(payload, dict):
        return False
    is_bash, cmd, _cwd = _extract_tool_command(payload)
    if not is_bash or not cmd or not GOAL_START_RE.search(cmd):
        return False
    pending_file = goal_path(gate_root, "pending")
    pending = gate.read_json(pending_file, None)
    if isinstance(pending, dict) and pending.get("mode") == MODE_GATED:
        pending["owner"] = cid
        if pending.get("state") == "pending_owner":
            pending["state"] = "active"
        save_goal(gate_root, cid, pending)
        try:
            os.remove(pending_file)
        except OSError:
            pass
        return True
    return False


def check_step_breakpoint(gate_root, cid, norm_event):
    """Cross-host PostToolUse `between_steps` handler. Returns canonical reply dict or None."""
    if not gate_root or not isinstance(norm_event, dict):
        return None
    if norm_event.get("tool_name") != "Bash":
        return None
    if exitrule.exit_status(norm_event)[0] != 0:
        return None
    is_bash, cmd, cwd = _extract_tool_command(norm_event)
    if not is_bash or not cmd or GOAL_START_RE.search(cmd):
        return None
    import harness
    h_doc, _err = harness.load_harness(gate_root)
    if not h_doc["breakpoints"].get("between_steps"):
        return None
    step_hit = None
    for words in _executable_segments(cmd, cwd or gate_root):
        step_hit = harness.matching_breakpoint(gate_root, " ".join(words))
        if step_hit:
            break
    if not step_hit:
        return None
    if h_doc.get("enforcement") == "shadow":
        msg = "[lucid-lab harness shadow] would pause at step breakpoint `{}`.".format(step_hit)
        return {
            "systemMessage": msg,
            "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg},
        }
    session_id = cid or norm_event.get("session_id") or norm_event.get("conversationId")
    if not session_id:
        return None
    pause_at_gate(
        gate_root,
        session_id,
        "STEP_BREAKPOINT:{}".format(step_hit),
        label="paused after step {}".format(step_hit),
    )
    msg = "lucid-lab harness: paused at step breakpoint `{}` for inspection/feedback before continuing.".format(step_hit)
    return {
        "systemMessage": msg,
        "hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": msg},
    }


def check_chained_breakpoint(gate_root, norm_event):
    """Cross-host PreToolUse guard denying Bash commands chaining another executable step after a breakpoint."""
    if not gate_root or not isinstance(norm_event, dict):
        return None
    is_bash, cmd, cwd = _extract_tool_command(norm_event)
    if not is_bash or not cmd:
        return None
    import harness
    h_doc, _err = harness.load_harness(gate_root)
    if not h_doc["breakpoints"].get("between_steps"):
        return None
    exec_segs = list(_executable_segments(cmd, cwd or gate_root))
    for idx, words in enumerate(exec_segs):
        step_hit = harness.matching_breakpoint(gate_root, " ".join(words))
        if step_hit and idx + 1 < len(exec_segs):
            next_cmd = " ".join(exec_segs[idx + 1])[:80]
            reason = (
                "lucid-lab harness: command chains another step (`{}`) after between_steps breakpoint `{}`; "
                "run `{}` on its own so the breakpoint can pause for inspection before continuing."
            ).format(next_cmd, step_hit, step_hit)
            if h_doc.get("enforcement") == "shadow":
                msg = "[lucid-lab harness shadow] would deny: " + reason
                return {
                    "systemMessage": msg,
                    "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": msg},
                }
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
    return None


def post_tool(payload, gate_root, cid):
    """Compatibility wrapper: bind pending owner on `ll goal start` and check `between_steps` breakpoints."""
    if not gate_root or not cid or not isinstance(payload, dict):
        return None
    is_bash, cmd, _cwd = _extract_tool_command(payload)
    if not is_bash or not cmd:
        return None
    if GOAL_START_RE.search(cmd):
        bind_pending_owner(gate_root, cid, payload)
        return None
    import runtime
    if isinstance(payload.get("tool_name"), str) and payload.get("tool_name"):
        norm = dict(payload)
        if not norm.get("hook_event_name") and not norm.get("host") and "tool_response" not in norm:
            norm["hook_event_name"] = "PostToolUse"
    else:
        had_host = bool(payload.get("host"))
        norm = runtime.normalize_event(payload, host="antigravity", action="post")
        if not had_host and "tool_response" not in payload and not payload.get("error"):
            norm.pop("host", None)
    reply = check_step_breakpoint(gate_root, cid, norm)
    return reply.get("systemMessage") if isinstance(reply, dict) else None


def suppress_task_track_stop(gate_root, cid):
    rec = load_goal(gate_root, cid)
    return bool(rec and not rec.get("synthetic_pause") and rec.get("state") in ("active", "finishing_handoff"))


def parse_validation_recipe(path, required_layers=None, required_checks=None):
    """Parse L1-L4 Markdown rows. Returns (open_blockers, unparsed_warning_or_none)."""
    layers = set(x.upper() for x in (required_layers or ["L1"]))
    explicit_checks = set(x.upper() for x in (required_checks or []))
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError as exc:
        return [], "cannot read validation recipe {}: {}".format(path, exc)

    rows_found = 0
    blockers = []
    for line in text.splitlines():
        m = RECIPE_ROW_RE.match(line.strip())
        if not m:
            continue
        rows_found += 1
        check_id = m.group(1).upper()
        status = m.group(2).lower()
        layer = check_id.split(".", 1)[0]
        needed = (check_id in explicit_checks) if explicit_checks else (layer in layers)
        if needed and status in ("gap", "fail"):
            blockers.append(("vr:{}:{}".format(check_id, status), "validation check {} is {}".format(check_id, status)))
    if rows_found == 0:
        return [], "no L1-L4 rows parsed in {}".format(path)
    return blockers, None


def _file_stamp(root, rel):
    full = os.path.join(root, rel)
    try:
        st = os.stat(full)
        return "{}:{}".format(st.st_size, st.st_mtime_ns)
    except OSError:
        return "missing"


def _refresh_sticky_companions(root, rec, new_block_reasons):
    sticky = rec.get("sticky_companion_blockers")
    if not isinstance(sticky, dict):
        sticky = {}
    # Drop entries whose file changed on disk since recorded.
    kept = {}
    for key, info in sticky.items():
        if not isinstance(info, dict):
            continue
        rel = info.get("file")
        stamp = info.get("stamp")
        if rel and stamp and _file_stamp(root, rel) == stamp:
            kept[key] = info
    # Capture any newly reported companion blockers.
    for msg in new_block_reasons or []:
        if not isinstance(msg, str) or not msg.strip():
            continue
        files = FILE_REL_RE.findall(msg)
        rel = files[0] if files else ""
        key = hashlib.sha256(msg.strip().encode("utf-8")).hexdigest()[:12]
        kept[key] = {"file": rel, "stamp": _file_stamp(root, rel) if rel else "", "message": msg.strip()[:220]}
    rec["sticky_companion_blockers"] = kept
    return [("companion:{}".format(k), v["message"]) for k, v in sorted(kept.items())]


def _check_slurm_active(slurm_watch, timeout_sec, deadline=None):
    if not isinstance(slurm_watch, dict) or not slurm_watch.get("enabled"):
        return False
    job_ids = [str(j).strip() for j in (slurm_watch.get("job_ids") or []) if str(j).strip()]
    if not job_ids or timeout_sec <= 0.1:
        return False
    cap = watchdog.remaining(deadline, SQUEUE_TIMEOUT)
    try:
        proc = subprocess.run(
            ["squeue", "-h", "-j", ",".join(job_ids)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=min(cap, timeout_sec),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and bool((proc.stdout or "").strip())


def evaluate(root, rec, cid, companion_block_reasons=None, budget=GOAL_STOP_BUDGET, deadline=None):
    """Evaluate exit criteria read-only within `budget` seconds."""
    eff_budget = watchdog.remaining(deadline, float(budget))
    eval_deadline = time.monotonic() + eff_budget
    blockers = []
    mtimes = []
    recipe_warning = None

    # 1. target_outputs
    for raw in rec.get("target_outputs") or []:
        rel = OVERWRITE_SUFFIX_RE.sub("", str(raw)).strip()
        if not rel:
            continue
        full = os.path.join(root, rel)
        if os.path.isdir(full):
            try:
                has_items = bool(os.listdir(full))
            except OSError:
                has_items = False
            if not has_items:
                blockers.append(("output:{}".format(rel), "target output directory is empty: {}".format(rel)))
            else:
                mtimes.append(_file_stamp(root, rel))
        elif os.path.isfile(full):
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            if size <= 0:
                blockers.append(("output:{}".format(rel), "target output file is empty: {}".format(rel)))
            else:
                mtimes.append(_file_stamp(root, rel))
        else:
            blockers.append(("output:{}".format(rel), "missing target output: {}".format(rel)))

    # 2. validation_recipe (L1-L4)
    recipe_rel = rec.get("validation_recipe_path")
    if recipe_rel:
        recipe_full = os.path.join(root, recipe_rel) if not os.path.isabs(recipe_rel) else recipe_rel
        if not os.path.isfile(recipe_full):
            blockers.append(("vr:missing:{}".format(recipe_rel), "missing validation recipe: {}".format(recipe_rel)))
        else:
            r_blockers, recipe_warning = parse_validation_recipe(
                recipe_full,
                required_layers=rec.get("required_layers"),
                required_checks=rec.get("required_checks"),
            )
            blockers.extend(r_blockers)
            mtimes.append(_file_stamp(root, recipe_rel))

    # 3. scilintr open findings (read-only)
    if rec.get("require_scilintr_clean", True) and time.monotonic() < eval_deadline:
        try:
            open_lint = gate.open_lint_scripts(root, cid) or []
            for item in open_lint:
                if isinstance(item, dict):
                    rel = item.get("file") or item.get("path") or "script"
                    rows = item.get("rows") or []
                    count = len(rows) if isinstance(rows, list) else 1
                elif isinstance(item, (tuple, list)) and item:
                    rel = str(item[0])
                    count = len(item[1]) if len(item) > 1 and isinstance(item[1], list) else 1
                else:
                    rel = str(item)
                    count = 1
                blockers.append(("lint:{}:{}".format(rel, count), "open scilintr finding(s) in {} ({})".format(rel, count)))
                mtimes.append(_file_stamp(root, rel))
        except Exception:
            pass

    # 4. loop_guard read-only check (never mutates loop_guard_seen.json)
    if rec.get("require_loop_guard_clean", True) and time.monotonic() < eval_deadline:
        if loop_guard.loops_mode(root) != "off":
            try:
                trees, tree_mod = loop_guard.trees_of(root)
                for analysis, tree in trees:
                    if time.monotonic() >= eval_deadline:
                        break
                    if hasattr(tree_mod, "stop_check"):
                        sc_code, sc_msg = tree_mod.stop_check(tree)
                        if sc_code == 3:
                            blockers.append(("loop:{}:stop".format(analysis), "loop_guard stop-check open for {}: {}".format(analysis, sc_msg)))
                    if hasattr(tree_mod, "evaluator_drift"):
                        drifted = tree_mod.evaluator_drift(tree, analysis)
                        if drifted:
                            blockers.append(("loop:{}:drift".format(analysis), "hashed evaluator drifted for {}".format(analysis)))
            except Exception:
                pass

    # 5. Sticky companion blockers
    blockers.extend(_refresh_sticky_companions(root, rec, companion_block_reasons))

    # 6. Optional SLURM watch
    slurm_active = _check_slurm_active(rec.get("slurm_watch"), eval_deadline - time.monotonic(), deadline=deadline)

    keys = sorted(k for k, _ in blockers)
    fp = hashlib.sha256(json.dumps(keys + sorted(mtimes), sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return {
        "open_blockers": blockers,
        "fingerprint": fp,
        "slurm_active": slurm_active,
        "recipe_warning": recipe_warning,
    }


def _handoff_armed_for(root, cid):
    rs = resume_run.load(root)
    return bool(rs and rs.get("state") == "armed" and (rs.get("owner") in (None, cid)))


def handle_stop(gate_root, cid, planner_text, companion_block_reasons=None, budget=GOAL_STOP_BUDGET, deadline=None):
    """Evaluate gated /goal contract on Stop. Returns continue prompt string or None."""
    rec = load_goal(gate_root, cid)
    if not rec:
        return None
    state = rec.get("state")
    if state == "paused_at_gate":
        return None
    if rec.get("synthetic_pause"):
        drop_goal(gate_root, cid)
        return None
    if state in ("awaiting_approval", "done", "blocked"):
        return None

    if state == "finishing_handoff":
        finish_reason = rec.get("finish_reason") or "done"
        if _handoff_armed_for(gate_root, cid) or rec.get("handoff_attempts", 0) >= 1:
            rec["state"] = finish_reason
            rec["finished_at"] = time.time()
            save_goal(gate_root, cid, rec)
            return None
        rec["handoff_attempts"] = rec.get("handoff_attempts", 0) + 1
        save_goal(gate_root, cid, rec)
        return (
            "Goal loop finished ({}). Write HANDOFF.md (including `## Next action`, plan {}, "
            "and open L1-L4 status), then run `hooks/ll handoff arm`."
        ).format(finish_reason, rec.get("plan_hash") or "none")

    ev = evaluate(
        gate_root,
        rec,
        cid,
        companion_block_reasons=companion_block_reasons,
        budget=budget,
        deadline=deadline,
    )
    if ev["slurm_active"]:
        save_goal(gate_root, cid, rec)
        return None

    open_blockers = ev["open_blockers"]
    fp = ev["fingerprint"]

    # Case A: All exit criteria met.
    if not open_blockers:
        if rec.get("auto_handoff", True) and not _handoff_armed_for(gate_root, cid) and rec.get("handoff_attempts", 0) < 1:
            rec["state"] = "finishing_handoff"
            rec["finish_reason"] = "done"
            rec["handoff_attempts"] = 1
            save_goal(gate_root, cid, rec)
            resume_run.request_for_session(gate_root, cid, reason="goal_done")
            return (
                "All goal criteria for plan {} passed. Write HANDOFF.md (with `## Next action`, "
                "results, receipts, and L1-L4 status), then run `hooks/ll handoff arm`."
            ).format(rec.get("plan_hash") or "none")
        rec["state"] = "done"
        rec["finished_at"] = time.time()
        save_goal(gate_root, cid, rec)
        return None

    # Update stall fingerprint.
    if rec.get("last_blocker_fp") == fp:
        rec["consecutive_same_fingerprint"] = rec.get("consecutive_same_fingerprint", 0) + 1
    else:
        rec["last_blocker_fp"] = fp
        rec["consecutive_same_fingerprint"] = 0

    max_iter = min(int(rec.get("max_iterations", DEFAULT_MAX_ITERATIONS)), MAX_GOAL_ITERATIONS_CAP)
    max_turn = min(int(rec.get("max_continuations_per_turn", DEFAULT_MAX_CONT_PER_TURN)), MAX_CONT_PER_TURN_CAP)
    iter_used = int(rec.get("iterations_used", 0))
    turn_used = int(rec.get("stop_hook_continuations_this_turn", 0))
    stalled = rec.get("consecutive_same_fingerprint", 0) >= STALL_THRESHOLD

    # Case B: Cap or stall reached.
    if iter_used >= max_iter or stalled:
        reason_tag = "stall" if stalled else "max_iterations"
        rec["block_reason"] = reason_tag
        if rec.get("auto_handoff", True) and rec.get("handoff_attempts", 0) < 1 and turn_used < MAX_CONT_PER_TURN_CAP:
            rec["state"] = "finishing_handoff"
            rec["finish_reason"] = "blocked"
            rec["handoff_attempts"] = 1
            save_goal(gate_root, cid, rec)
            resume_run.request_for_session(gate_root, cid, reason="goal_blocked")
            return (
                "Goal loop stopped ({}). Write HANDOFF.md summarizing open blockers and `## Next action`, "
                "then run `hooks/ll handoff arm`."
            ).format(reason_tag)
        rec["state"] = "blocked"
        rec["finished_at"] = time.time()
        save_goal(gate_root, cid, rec)
        return None

    if turn_used >= max_turn:
        save_goal(gate_root, cid, rec)
        return None

    # Case C: Continue with bounded progress prompt.
    rec["iterations_used"] = iter_used + 1
    rec["stop_hook_continuations_this_turn"] = turn_used + 1
    save_goal(gate_root, cid, rec)

    bullets = "\n".join("- {}".format(msg) for _, msg in open_blockers[:12])
    return (
        "Goal loop iteration {}/{} (turn continuation {}/{}) · plan {}\n"
        "Open exit criteria:\n{}\n"
        "If fixing an item requires an unplanned impactful choice, stop and emit "
        "`Human gate: UNPLANNED_CHOICE — <choice>` instead of guessing."
    ).format(
        rec["iterations_used"],
        max_iter,
        rec["stop_hook_continuations_this_turn"],
        max_turn,
        rec.get("plan_hash") or "none",
        bullets,
    )


def _cmd_start(args):
    root = _find_project_root(os.getcwd())
    plan_hash = args.plan.strip().lower()
    ap_path = _approval_path(root, plan_hash)
    if not os.path.isfile(ap_path):
        print("goal start refused: plan {} is not approved (missing {})".format(plan_hash, ap_path), file=sys.stderr)
        return 1
    approval = gate.read_approval(ap_path) or {}
    plan_text = approval.get("text") or approval.get("plan") or ""
    outputs = list(args.output or []) or _outputs_from_plan_text(plan_text)
    recipe = args.recipe or _discover_recipe_path(root, args.analysis)
    layers = [x.strip().upper() for x in (args.layers or "L1").split(",") if x.strip()]
    checks = [x.strip().upper() for x in (args.checks or "").split(",") if x.strip()]
    job_ids = [x.strip() for x in (args.slurm_jobs or "").split(",") if x.strip()]
    sid = _resolve_session(args.session)
    state = "pending_owner" if sid == "pending" else "active"
    rec = _default_goal_record(
        owner=sid,
        plan_hash=plan_hash,
        analysis_path=args.analysis,
        target_outputs=outputs,
        validation_recipe_path=recipe,
        required_layers=layers,
        required_checks=checks,
        require_scilintr_clean=not args.no_lint,
        require_loop_guard_clean=not args.no_loop_guard,
        max_iterations=args.max_iter,
        max_continuations_per_turn=args.max_turn_cont,
        auto_handoff=not args.no_handoff,
        slurm_watch={
            "enabled": bool(job_ids),
            "job_ids": job_ids,
            "cron": args.slurm_cron or "*/10 * * * *",
            "max_running_jobs": 10,
        },
        state=state,
    )
    save_goal(root, sid, rec)
    print(json.dumps({"state": rec["state"], "owner": sid, "plan_hash": plan_hash, "target_outputs": outputs, "validation_recipe_path": recipe}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage a gated Lucid Lab /goal contract.")
    sub = parser.add_subparsers(dest="action")

    p_start = sub.add_parser("start")
    p_start.add_argument("--plan", required=True)
    p_start.add_argument("--analysis", default=None)
    p_start.add_argument("--output", action="append", default=[])
    p_start.add_argument("--recipe", default=None)
    p_start.add_argument("--layers", default="L1")
    p_start.add_argument("--checks", default="")
    p_start.add_argument("--max-iter", type=int, default=DEFAULT_MAX_ITERATIONS)
    p_start.add_argument("--max-turn-cont", type=int, default=DEFAULT_MAX_CONT_PER_TURN)
    p_start.add_argument("--no-handoff", action="store_true")
    p_start.add_argument("--no-lint", action="store_true")
    p_start.add_argument("--no-loop-guard", action="store_true")
    p_start.add_argument("--slurm-jobs", default="")
    p_start.add_argument("--slurm-cron", default="*/10 * * * *")
    p_start.add_argument("--session", default=None)

    for name in ("status", "check", "resume", "clear"):
        sp = sub.add_parser(name)
        sp.add_argument("--session", default=None)

    p_pause = sub.add_parser("pause")
    p_pause.add_argument("--reason", required=True)
    p_pause.add_argument("--session", default=None)

    parsed = parser.parse_args(argv)
    if not parsed.action:
        parser.print_help()
        return 2

    if parsed.action == "start":
        return _cmd_start(parsed)

    root = _find_project_root(os.getcwd())
    sid = _resolve_session(parsed.session)
    rec = load_goal(root, sid)

    if parsed.action == "status":
        print(json.dumps(rec) if rec else "no gated goal contract")
        return 0
    if parsed.action == "clear":
        removed = drop_goal(root, sid)
        print("cleared" if removed else "no gated goal contract")
        return 0
    if parsed.action == "pause":
        pause_at_gate(root, sid, "MANUAL_PAUSE", label=parsed.reason)
        print("paused")
        return 0
    if not rec:
        print("no gated goal contract", file=sys.stderr)
        return 1
    if parsed.action == "resume":
        paused_hash = rec.get("paused_plan_hash")
        if rec.get("pause_reason") in ("READY", "READY_WITH_ASSUMPTIONS") and paused_hash:
            if not os.path.isfile(_approval_path(root, paused_hash)):
                print("cannot resume: plan {} is not approved".format(paused_hash), file=sys.stderr)
                return 1
        if rec.get("synthetic_pause"):
            drop_goal(root, sid)
            print("resumed")
            return 0
        rec["state"] = "active"
        rec["pause_reason"] = None
        rec["paused_plan_hash"] = None
        rec["stop_hook_continuations_this_turn"] = 0
        rec["consecutive_same_fingerprint"] = 0
        save_goal(root, sid, rec)
        print("resumed")
        return 0
    if parsed.action == "check":
        if rec.get("state") == "paused_at_gate":
            print(json.dumps({"state": "paused_at_gate", "pause_reason": rec.get("pause_reason")}))
            return 2
        ev = evaluate(root, rec, sid)
        print(json.dumps({
            "state": rec.get("state"),
            "open_blockers": [{"key": k, "message": m} for k, m in ev["open_blockers"]],
            "slurm_active": ev["slurm_active"],
            "recipe_warning": ev["recipe_warning"],
        }))
        return 3 if ev["open_blockers"] else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
