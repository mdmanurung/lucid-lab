"""Antigravity PreToolUse guardrails and PostToolUse spawn provenance recorder.

PreToolUse rules (strict precedence: deny > force_ask > ask > allow):
  - deny editing workers (`workspace: "share"|"branch"`) on gated repos without an approved plan
    (`swarm`, `run_workflow` AST scan, defensive `invoke_subagent`).
  - force_ask on `swarm(action="kill")` when unlanded commits, dirty worktree, unlanded receipts,
    or indeterminate share/branch workspace state exists (<= 4 s cumulative git cap).
  - destructive git commands (P0 + P1 rules in separate constant tables, reusing loop_guard.git_calls).
  - force_ask on writes under `data/` (file tools + shell redirects/writers; read-only allowed).
  - `schedule`: deny consent phrases in `Prompt`; force_ask on `IsDaemon: true` or unbounded
    `CronExpression` (MaxIterations unset or > 10) without an approved plan.
  - opt-in `auto_route_swarm` overwrite when `.lucid-lab/models.json` pins `swarm_model`.

PostToolUse provenance:
  - Appends `lucid-lab.spawn.v1` (schema_version: 1) records to `.lucid-lab/spawns.jsonl`
    for `swarm`, `run_workflow`, `invoke_subagent`, and `schedule`. Never mutates `receipts.jsonl`.
"""

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import gate  # noqa: E402
import harness  # noqa: E402
import loop_guard  # noqa: E402
import mode as mode_mod  # noqa: E402
import model_tier  # noqa: E402
import task_track  # noqa: E402

SPAWN_SCHEMA = "lucid-lab.spawn.v1"
SPAWN_SCHEMA_VERSION = 1
SPAWNS_FILE = os.path.join(".lucid-lab", "spawns.jsonl")
ORCH_TOOLS = ("swarm", "run_workflow", "invoke_subagent", "schedule")
EDIT_FILE_TOOLS = (
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "apply_patch",
)
EDITING_WORKSPACES = ("share", "branch")
DECISION_RANK = {"allow": 0, "ask": 1, "force_ask": 2, "deny": 3}
MAX_SCRIPT_BYTES = 256 * 1024
MAX_TAIL_BYTES = 2 * 1024 * 1024
KILL_GIT_BUDGET_SECONDS = 4.0
GIT_CALL_TIMEOUT = 2.0
MAX_SCHEDULE_ITERATIONS = 10
MAX_PROMPT_SNIPPET = 200
PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+?)\s*$", re.M)
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
WORKTREE_PATH_RE = re.compile(r"""(?:workspace(?:_path)?|worktree)\s*[:=]\s*["']?(/[^\s"',}]+)""", re.I)
REDIRECT_RE = re.compile(r"(?:>>?\|?|>\s*&?)\s*([^\s;&|<>'\"]+|'[^']*'|\"[^\"]*\")")
INPLACE_SCRIPT_RE = re.compile(r"^(?:sed|gsed|perl)$")
SHELL_WORDS_SPLIT_RE = re.compile(r"&&|\|\||;|\n|\|")

# P0 destructive git rules (always force_ask).
GIT_P0_RULES = (
    ("reset_hard", "force_ask", "git reset --hard discards uncommitted work"),
    ("push_force", "force_ask", "git push --force / -f / +refspec can overwrite remote history"),
)

# P1 destructive git rules (separate constant table for easy policy tuning).
GIT_P1_RULES = (
    ("clean_force", "force_ask", "git clean -f removes untracked files permanently"),
    ("checkout_dot", "force_ask", "git checkout -- . discards working-tree edits"),
    ("restore_dot", "force_ask", "git restore . discards working-tree edits"),
    ("branch_delete_force", "force_ask", "git branch -D force-deletes an unmerged branch"),
    ("push_force_with_lease_main", "force_ask", "git push --force-with-lease targeting main/master rewrites shared history"),
    ("push_force_with_lease", "ask", "git push --force-with-lease can rewrite remote history"),
    ("stash_drop", "ask", "git stash drop permanently discards a stashed change"),
    ("stash_clear", "ask", "git stash clear permanently discards all stashed changes"),
)

GIT_P0_MAP = {name: (decision, msg) for name, decision, msg in GIT_P0_RULES}
GIT_P1_MAP = {name: (decision, msg) for name, decision, msg in GIT_P1_RULES}
PROTECTED_BRANCHES = frozenset({"main", "master", "refs/heads/main", "refs/heads/master"})


def merge_decisions(base, candidate):
    """Combine two PreToolUse reply dicts with strict precedence deny > force_ask > ask > allow."""
    if not candidate:
        return base or {"decision": "allow"}
    if not base:
        return _clean_pre_reply(candidate)
    b_dec = base.get("decision") if base.get("decision") in DECISION_RANK else "allow"
    c_dec = candidate.get("decision") if candidate.get("decision") in DECISION_RANK else "allow"
    b_rank, c_rank = DECISION_RANK[b_dec], DECISION_RANK[c_dec]
    if c_rank > b_rank:
        winner = _clean_pre_reply(candidate)
    elif b_rank > c_rank:
        winner = _clean_pre_reply(base)
    else:
        winner = _clean_pre_reply(base)
        b_reason = base.get("reason") or ""
        c_reason = candidate.get("reason") or ""
        if c_reason and c_reason not in b_reason:
            winner["reason"] = "{}; {}".format(b_reason, c_reason) if b_reason else c_reason
        if "overwrite" in candidate and "overwrite" not in winner and winner["decision"] != "deny":
            winner["overwrite"] = candidate["overwrite"]
        if "permissionOverrides" in candidate and "permissionOverrides" not in winner:
            winner["permissionOverrides"] = candidate["permissionOverrides"]
    if winner["decision"] == "deny":
        winner.pop("overwrite", None)
    return winner


def _clean_pre_reply(reply):
    dec = reply.get("decision") if reply.get("decision") in DECISION_RANK else "allow"
    out = {"decision": dec}
    if isinstance(reply.get("reason"), str) and reply["reason"]:
        out["reason"] = reply["reason"]
    if dec != "deny" and isinstance(reply.get("overwrite"), dict) and reply["overwrite"]:
        out["overwrite"] = dict(reply["overwrite"])
    if isinstance(reply.get("permissionOverrides"), list) and reply["permissionOverrides"]:
        out["permissionOverrides"] = list(reply["permissionOverrides"])
    return out


def _is_gate_active(gate_root, session_id=None, cwd=None):
    if not gate_root:
        return False
    return not mode_mod.is_ungated(gate_root, session_id, cwd)


def _read_tail_jsonl(path, max_bytes=MAX_TAIL_BYTES):
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    try:
        with open(path, "rb") as handle:
            length = handle.seek(0, 2)
            offset = max(0, length - max_bytes)
            handle.seek(offset)
            if offset:
                handle.readline()
            raw = handle.read(max_bytes)
    except OSError:
        return []
    rows = []
    for line in raw.splitlines():
        try:
            obj = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _extract_worker_names(args):
    base = args.get("name")
    if not isinstance(base, str) or not base:
        return []
    tasks = args.get("tasks")
    if isinstance(tasks, list) and tasks:
        return ["{}-{}".format(base, idx) for idx in range(1, len(tasks) + 1)]
    count = args.get("n")
    if isinstance(count, int) and not isinstance(count, bool) and count > 1:
        return ["{}-{}".format(base, idx) for idx in range(1, count + 1)]
    return [base]


def _resolve_ast_value(node, env_map, workflow_args):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Name):
        if node.id in env_map:
            return env_map[node.id], True
        return None, False
    if isinstance(node, ast.Subscript):
        if isinstance(node.value, ast.Name) and node.value.id == "args":
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                key = node.slice.value
                if isinstance(workflow_args, dict) and key in workflow_args:
                    val = workflow_args[key]
                    return (val, True) if isinstance(val, str) else (None, False)
                return None, False
        return None, False
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if (
            node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "args"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            key = node.args[0].value
            if isinstance(workflow_args, dict) and key in workflow_args:
                val = workflow_args[key]
                return (val, True) if isinstance(val, str) else (None, False)
            if len(node.args) >= 2:
                return _resolve_ast_value(node.args[1], env_map, workflow_args)
            return "inherit", True
    return None, False


def scan_workflow_workspaces(args, cwd):
    """Return (editing_workspaces, unresolved_dynamic_count, error_message_or_none)."""
    script_text = args.get("Script")
    script_path = args.get("ScriptPath")
    workflow_args = args.get("Args") if isinstance(args.get("Args"), dict) else {}
    source = None
    if isinstance(script_text, str) and script_text.strip():
        if len(script_text.encode("utf-8", "replace")) > MAX_SCRIPT_BYTES:
            return [], 0, "inline run_workflow Script exceeds 256 KB static scan limit"
        source = script_text
    elif isinstance(script_path, str) and script_path.strip():
        resolved = script_path if os.path.isabs(script_path) else os.path.join(cwd, script_path)
        if not os.path.isfile(resolved) or os.path.islink(resolved):
            return [], 0, "cannot read run_workflow ScriptPath {!r} to verify workspace mode".format(script_path)
        try:
            if os.path.getsize(resolved) > MAX_SCRIPT_BYTES:
                return [], 0, "run_workflow ScriptPath exceeds 256 KB static scan limit"
            with open(resolved, encoding="utf-8") as handle:
                source = handle.read()
        except OSError as exc:
            return [], 0, "cannot read run_workflow ScriptPath {!r}: {}".format(script_path, exc)
    else:
        return [], 0, None

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [], 0, "cannot parse run_workflow Script for workspace check: {}".format(exc)

    env_map = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val, ok = _resolve_ast_value(node.value, env_map, workflow_args)
            if ok and isinstance(val, str):
                env_map[node.targets[0].id] = val

    editing = set()
    unresolved = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        is_agent = (
            (isinstance(node.func, ast.Name) and node.func.id == "agent")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "agent")
        )
        if not is_agent:
            continue
        ws_val = None
        resolved_ok = True
        for kw in node.keywords:
            if kw.arg == "workspace":
                ws_val, resolved_ok = _resolve_ast_value(kw.value, env_map, workflow_args)
                break
        else:
            if len(node.args) >= 5:
                ws_val, resolved_ok = _resolve_ast_value(node.args[4], env_map, workflow_args)
        if not resolved_ok:
            unresolved += 1
        elif isinstance(ws_val, str) and ws_val in EDITING_WORKSPACES:
            editing.add(ws_val)
    return sorted(editing), unresolved, None


def _check_approved_plan(gate_root, session_id):
    """Return (ok_bool, deny_reason_or_none)."""
    policy = gate.load_config(gate_root)
    approvals = gate.active_approvals(gate_root, policy, session_id=session_id)
    if approvals is None:
        return False, gate.scan_timeout_message(gate_root)
    if not approvals:
        return False, None
    return True, None


def _check_editing_worker_gate(tool_name, args, cwd, gate_root, session_id):
    if not _is_gate_active(gate_root, session_id, cwd):
        return None
    if tool_name == "swarm":
        if args.get("action") != "add":
            return None
        ws = args.get("workspace") or "inherit"
        if ws not in EDITING_WORKSPACES:
            return None
        ok, err_reason = _check_approved_plan(gate_root, session_id)
        if not ok:
            reason = err_reason or (
                "swarm(action=\"add\", workspace={!r}) requires an approved plan on a gated repository. "
                "Get plan approval (`approve`) or use workspace=\"inherit\" for read-only work.".format(ws)
            )
            return {"decision": "deny", "reason": reason}
        return None

    if tool_name == "run_workflow":
        editing, unresolved, scan_err = scan_workflow_workspaces(args, cwd)
        if not editing and not unresolved and not scan_err:
            return None
        ok, err_reason = _check_approved_plan(gate_root, session_id)
        if ok:
            return None
        if err_reason:
            return {"decision": "deny", "reason": err_reason}
        if scan_err:
            return {"decision": "deny", "reason": "{} (gated repo with no active approved plan)".format(scan_err)}
        if editing:
            return {
                "decision": "deny",
                "reason": (
                    "run_workflow requests editing worker workspace ({}) without an active approved plan. "
                    "Approve a plan (`approve`) or use workspace=\"inherit\" for read-only workflows."
                    .format(", ".join(editing))
                ),
            }
        return {
            "decision": "deny",
            "reason": (
                "run_workflow passes a dynamic workspace value that cannot be verified statically "
                "on a gated repository without an active approved plan."
            ),
        }

    if tool_name == "invoke_subagent":
        ws = args.get("workspace") or args.get("Workspace") or "inherit"
        if isinstance(ws, str) and ws in EDITING_WORKSPACES:
            ok, err_reason = _check_approved_plan(gate_root, session_id)
            if not ok:
                reason = err_reason or (
                    "invoke_subagent(workspace={!r}) requires an approved plan on a gated repository. "
                    "Approve a plan (`approve`) or use workspace=\"inherit\".".format(ws)
                )
                return {"decision": "deny", "reason": reason}
    return None


def _run_git_capped(git_args, timeout_sec):
    if timeout_sec <= 0.05:
        return None
    try:
        proc = subprocess.run(
            ["git"] + list(git_args),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            universal_newlines=True,
            timeout=min(GIT_CALL_TIMEOUT, timeout_sec),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _head_commit(repo_path, timeout_sec):
    out = _run_git_capped(["-C", repo_path, "rev-parse", "HEAD"], timeout_sec)
    return out.strip() if out and out.strip() else None


def _check_swarm_kill(args, gate_root):
    if not gate_root or args.get("action") != "kill":
        return None
    target = args.get("name")
    if not isinstance(target, str) or not target:
        return None

    spawns = _read_tail_jsonl(os.path.join(gate_root, SPAWNS_FILE))
    active = []
    killed = set()
    landed = set()
    for rec in spawns:
        if rec.get("tool") != "swarm":
            continue
        names = rec.get("worker_names") if isinstance(rec.get("worker_names"), list) else []
        action = rec.get("action")
        if action == "kill":
            killed.update(names)
        elif action == "landed":
            landed.update(names)
        elif action == "add":
            active.append(rec)

    matched = []
    for rec in active:
        names = rec.get("worker_names") if isinstance(rec.get("worker_names"), list) else []
        alive_names = [n for n in names if n not in killed]
        if not alive_names:
            continue
        if target in alive_names or any(n.startswith(target + "-") for n in alive_names):
            matched.append((rec, alive_names))

    if not matched:
        return {
            "decision": "force_ask",
            "reason": (
                "No spawn record found for swarm worker {!r}; cannot verify whether an ephemeral "
                "workspace has unlanded commits or receipts before kill."
            ).format(target),
        }

    receipts = _read_tail_jsonl(os.path.join(gate_root, ".lucid-lab", "receipts.jsonl"))
    deadline = time.monotonic() + KILL_GIT_BUDGET_SECONDS
    reasons = []
    parent_head_cache = None

    for rec, alive_names in matched:
        ws = rec.get("workspace") or "inherit"
        child_ids = set(rec.get("child_conversation_ids") or [])
        spawn_ts = rec.get("ts") if isinstance(rec.get("ts"), (int, float)) else None
        ws_paths = [p for p in (rec.get("workspace_paths") or []) if isinstance(p, str) and p]
        unlanded_names = [n for n in alive_names if n not in landed]

        has_unlanded_receipt = False
        if unlanded_names and receipts:
            for rrow in receipts:
                rsid = rrow.get("session_id")
                rts = rrow.get("ts") if isinstance(rrow.get("ts"), (int, float)) else None
                rcwd = rrow.get("cwd") if isinstance(rrow.get("cwd"), str) else ""
                if rsid and rsid in child_ids:
                    has_unlanded_receipt = True
                    break
                if spawn_ts is not None and rts is not None and rts >= spawn_ts and ws_paths:
                    if any(rcwd == wp or rcwd.startswith(wp + os.sep) for wp in ws_paths):
                        has_unlanded_receipt = True
                        break
        if has_unlanded_receipt:
            reasons.append("worker {!r} has unlanded receipts".format(",".join(unlanded_names)))
            continue

        if ws == "inherit":
            continue

        if not ws_paths:
            reasons.append(
                "cannot verify whether {} workspace for worker {!r} has unlanded edits".format(
                    ws, ",".join(alive_names)
                )
            )
            continue

        base_head = rec.get("parent_head")
        if not base_head:
            if parent_head_cache is None:
                parent_head_cache = _head_commit(gate_root, deadline - time.monotonic())
            base_head = parent_head_cache

        for wp in ws_paths:
            if not os.path.isdir(wp):
                reasons.append("recorded {} workspace {!r} is missing on disk".format(ws, wp))
                continue
            status_out = _run_git_capped(["-C", wp, "status", "--porcelain"], deadline - time.monotonic())
            if status_out is None:
                reasons.append("git status check timed out or failed for {!r}".format(wp))
            elif status_out.strip():
                reasons.append("worker {!r} has uncommitted changes in {!r}".format(",".join(alive_names), wp))
            if base_head:
                rev_out = _run_git_capped(
                    ["-C", wp, "rev-list", "--count", "HEAD", "--not", base_head],
                    deadline - time.monotonic(),
                )
                if rev_out is None:
                    reasons.append("git rev-list check timed out or failed for {!r}".format(wp))
                else:
                    try:
                        ahead = int(rev_out.strip())
                    except ValueError:
                        ahead = 1
                    if ahead > 0:
                        reasons.append(
                            "worker {!r} has {} unlanded commit(s) in {!r}".format(
                                ",".join(alive_names), ahead, wp
                            )
                        )

    if reasons:
        return {"decision": "force_ask", "reason": "Before killing swarm worker: {}.".format("; ".join(reasons))}
    return None


def _resolve_git_subcommand(where, git_dir, sub, rest, inline, alias_cache):
    for _ in range(3):
        if sub in loop_guard.KNOWN_SUBCOMMANDS:
            break
        key = (where, git_dir)
        if key not in alias_cache:
            alias_cache[key] = loop_guard.configured_aliases(where, git_dir)
        merged = dict(alias_cache[key], **inline)
        value = merged.get(sub)
        if not value or value.startswith("!"):
            break
        words = value.split()
        sub, rest = words[0], words[1:] + list(rest)
    return sub, rest


def _is_disposable_explore_branch(branch):
    if not isinstance(branch, str) or not branch:
        return False
    return branch.startswith("exp/") or branch.startswith("detour/")


def _check_destructive_git(command, cwd, gate_root, explore_fuse=False):
    if not gate_root or not isinstance(command, str) or not command.strip():
        return None
    alias_cache = {}
    best = None
    for where, git_dir, sub, rest, inline in loop_guard.git_calls(command, cwd):
        real_sub, real_rest = _resolve_git_subcommand(where, git_dir, sub, rest, inline, alias_cache)
        opts = loop_guard.options_of(real_rest)
        if opts & {"--help", "-h"}:
            continue

        matched_rules = []
        if real_sub == "reset" and "--hard" in opts:
            if explore_fuse:
                branch = mode_mod.current_branch(where)
                if not _is_disposable_explore_branch(branch):
                    matched_rules.append(GIT_P0_MAP["reset_hard"])
            else:
                matched_rules.append(GIT_P0_MAP["reset_hard"])
        elif real_sub == "push" and not (opts & {"--dry-run", "-n"}):
            positional = [w for w in real_rest if w != "--" and not w.startswith("-")]
            has_short_f = any(
                w.startswith("-") and not w.startswith("--") and "f" in w[1:]
                for w in opts
            )
            has_plus_ref = any(w.startswith("+") and len(w) > 1 for w in positional[1:])
            if "--force" in opts or has_short_f or has_plus_ref:
                matched_rules.append(GIT_P0_MAP["push_force"])
            elif not explore_fuse and any(w == "--force-with-lease" or w.startswith("--force-with-lease=") for w in opts):
                if any(w in PROTECTED_BRANCHES or w.endswith(":main") or w.endswith(":master") for w in positional[1:]):
                    matched_rules.append(GIT_P1_MAP["push_force_with_lease_main"])
                else:
                    matched_rules.append(GIT_P1_MAP["push_force_with_lease"])
        elif not explore_fuse and real_sub == "clean" and not (opts & {"--dry-run", "-n"}):
            has_f = "--force" in opts or any(
                w.startswith("-") and not w.startswith("--") and "f" in w[1:]
                for w in opts
            )
            if has_f:
                matched_rules.append(GIT_P1_MAP["clean_force"])
        elif not explore_fuse and real_sub == "checkout":
            if "--" in real_rest:
                after = real_rest[real_rest.index("--") + 1 :]
                if "." in after:
                    matched_rules.append(GIT_P1_MAP["checkout_dot"])
        elif not explore_fuse and real_sub == "restore":
            positional = [w for w in real_rest if w != "--" and not w.startswith("-")]
            if "." in positional:
                matched_rules.append(GIT_P1_MAP["restore_dot"])
        elif not explore_fuse and real_sub == "branch":
            if "-D" in opts or any(w.startswith("-") and not w.startswith("--") and "D" in w[1:] for w in opts):
                matched_rules.append(GIT_P1_MAP["branch_delete_force"])
        elif not explore_fuse and real_sub == "stash":
            positional = [w for w in real_rest if not w.startswith("-")]
            if positional and positional[0] == "drop":
                matched_rules.append(GIT_P1_MAP["stash_drop"])
            elif positional and positional[0] == "clear":
                matched_rules.append(GIT_P1_MAP["stash_clear"])

        for decision, msg in matched_rules:
            cand = {"decision": decision, "reason": msg}
            best = merge_decisions(best, cand)
    return best


def _is_under_data(target, cwd, gate_root):
    if not isinstance(target, str) or not target.strip():
        return None
    cleaned = target.strip().strip("'\"")
    if not cleaned:
        return None
    data_dir = os.path.realpath(os.path.join(gate_root, "data"))
    resolved = os.path.realpath(os.path.join(cwd, os.path.expanduser(cleaned)))
    if resolved == data_dir or resolved.startswith(data_dir + os.sep):
        raw_dir = os.path.join(data_dir, "raw")
        if resolved == raw_dir or resolved.startswith(raw_dir + os.sep):
            return "data/raw"
        return "data"
    return None


def _file_tool_targets(tool_name, args):
    if tool_name == "apply_patch":
        patch_text = args.get("patch") or args.get("Patch") or args.get("content") or ""
        if isinstance(patch_text, str):
            return PATCH_FILE_RE.findall(patch_text)
        return []
    targets = []
    for key in ("Path", "TargetFile", "file_path", "path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            targets.append(val)
    return targets


def _check_data_writes(tool_name, args, cwd, gate_root, raw_only=False):
    if not gate_root:
        return None
    def _matches(hit):
        return (hit == "data/raw") if raw_only else bool(hit)
    if tool_name in EDIT_FILE_TOOLS:
        for target in _file_tool_targets(tool_name, args):
            hit = _is_under_data(target, cwd, gate_root)
            if _matches(hit):
                return {
                    "decision": "force_ask",
                    "reason": "Write under {}/ ({}) requires explicit confirmation.".format(hit, target),
                }
        return None

    if tool_name != "run_command":
        return None
    command = args.get("CommandLine") or ""
    if not isinstance(command, str) or "data" not in command:
        return None

    # 1. Shell redirections (> / >> / >|).
    for match in REDIRECT_RE.finditer(command):
        dest = match.group(1)
        if dest.startswith("&") or dest in ("/dev/null", "/dev/stdout", "/dev/stderr"):
            continue
        hit = _is_under_data(dest, cwd, gate_root)
        if _matches(hit):
            return {
                "decision": "force_ask",
                "reason": "Shell redirection writes under {}/ ({}); confirm explicitly.".format(hit, dest),
            }

    # 2. Mutating shell commands via loop_guard.simple_commands.
    for words, folder, _env in loop_guard.simple_commands(command, cwd):
        if not words:
            continue
        exe = os.path.basename(words[0])
        rest = words[1:]
        if exe in gate.WRITE_ALL:
            for arg in rest:
                if arg.startswith("-"):
                    continue
                hit = _is_under_data(arg, folder, gate_root)
                if _matches(hit):
                    return {
                        "decision": "force_ask",
                        "reason": "{} targets {}/ ({}); confirm explicitly.".format(exe, hit, arg),
                    }
        elif exe in gate.WRITE_LAST:
            non_opts = [w for w in rest if not w.startswith("-")]
            if len(non_opts) >= 2:
                dest = non_opts[-1]
                hit = _is_under_data(dest, folder, gate_root)
                if _matches(hit):
                    return {
                        "decision": "force_ask",
                        "reason": "{} writes to {}/ ({}); confirm explicitly.".format(exe, hit, dest),
                    }
        elif INPLACE_SCRIPT_RE.match(exe):
            if any(w == "-i" or w.startswith("-i") or w == "--in-place" or w.startswith("--in-place=") for w in rest):
                for arg in rest:
                    if arg.startswith("-"):
                        continue
                    hit = _is_under_data(arg, folder, gate_root)
                    if _matches(hit):
                        return {
                            "decision": "force_ask",
                            "reason": "{} -i modifies {}/ ({}) in place; confirm explicitly.".format(exe, hit, arg),
                        }
        elif exe == "git":
            for where, _gdir, sub, grest, _inline in loop_guard.git_calls(" ".join(words), folder):
                if sub in ("checkout", "restore"):
                    paths = grest[grest.index("--") + 1 :] if "--" in grest else [w for w in grest if not w.startswith("-")]
                    for arg in paths:
                        hit = _is_under_data(arg, where, gate_root)
                        if _matches(hit):
                            return {
                                "decision": "force_ask",
                                "reason": "git {} modifies {}/ ({}); confirm explicitly.".format(sub, hit, arg),
                            }
    return None


def _prompt_has_consent_phrase(prompt_text):
    if not isinstance(prompt_text, str) or not prompt_text.strip():
        return None
    for line in prompt_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if (
            gate.APPROVE.match(stripped)
            or gate.EXPLORE_GRANT.match(stripped)
            or gate.GATE_TOGGLE.match(stripped)
            or mode_mod.MODE_CMD.match(stripped)
            or gate.SEND_PACKET.search(stripped)
            or gate.CONFIRM_WRITE.search(stripped)
        ):
            return stripped[:80]
    return None


def _check_schedule(args, gate_root, session_id, check_runaway=True):
    prompt_text = args.get("Prompt") or ""
    consent_hit = _prompt_has_consent_phrase(prompt_text)
    if consent_hit:
        return {
            "decision": "deny",
            "reason": "schedule Prompt cannot contain gate consent phrase ({!r}).".format(consent_hit),
        }
    if not check_runaway:
        return None
    is_daemon = bool(args.get("IsDaemon"))
    has_cron = isinstance(args.get("CronExpression"), str) and bool(args["CronExpression"].strip())
    max_iter = args.get("MaxIterations")
    unbounded_cron = has_cron and (
        not isinstance(max_iter, int) or isinstance(max_iter, bool) or max_iter > MAX_SCHEDULE_ITERATIONS
    )
    if is_daemon or unbounded_cron:
        ok, err_reason = _check_approved_plan(gate_root, session_id)
        if not ok:
            if err_reason:
                return {"decision": "deny", "reason": err_reason}
            kind = "daemon schedule" if is_daemon else "unbounded cron schedule (MaxIterations unset or > {})".format(MAX_SCHEDULE_ITERATIONS)
            return {
                "decision": "force_ask",
                "reason": "{} without an approved plan requires explicit confirmation.".format(kind),
            }
    return None


def _maybe_route_swarm_model(tool_name, args, gate_root):
    if tool_name != "swarm" or args.get("action") != "add" or args.get("model"):
        return None, None
    models_doc, error = model_tier.load_models_doc(gate_root)
    if not models_doc.get("auto_route_swarm"):
        return None, error
    role = args.get("name") if isinstance(args.get("name"), str) else None
    tier, _source = model_tier.resolve_tier(models_doc, role=role)
    mapped = model_tier.resolve_swarm_model(models_doc, tier)
    if mapped:
        return {"model": mapped}, error
    return None, error


def _find_transcript_record(records, step_idx):
    if not records or step_idx is None:
        return None
    for rec in reversed(records):
        if rec.get("step_index") == step_idx:
            return rec
    return None


def _record_spawn(payload, gate_root, records):
    call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = call.get("name") or ""
    if tool_name not in ORCH_TOOLS or not gate_root:
        return
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    parent_cid = payload.get("conversationId") or ""
    step_idx = payload.get("stepIdx")
    rec = _find_transcript_record(records, step_idx)
    content = (rec.get("content") if isinstance(rec, dict) else "") or ""

    child_ids = []
    seen = set()
    for found in UUID_RE.findall(content):
        low = found.lower()
        if low != parent_cid.lower() and low not in seen:
            seen.add(low)
            child_ids.append(found)

    ws_paths = []
    for found in WORKTREE_PATH_RE.findall(content):
        if found not in ws_paths:
            ws_paths.append(found)

    rec_status = (rec.get("status") if isinstance(rec, dict) else "") or ""
    err_val = payload.get("error")
    if err_val or rec_status == "ERROR":
        status = "error"
    elif rec_status == "RUNNING":
        status = "pending"
    else:
        status = "ok"

    worker_names = _extract_worker_names(args) if tool_name == "swarm" else []
    action = args.get("action") if tool_name == "swarm" else None
    ws = args.get("workspace") or args.get("Workspace") or ("inherit" if tool_name in ("swarm", "invoke_subagent") else None)

    models_doc, _err = model_tier.load_models_doc(gate_root)
    role_hint = args.get("name") if tool_name == "swarm" else None
    wf_hint = args.get("ScriptPath") if tool_name == "run_workflow" else None
    tier, tier_source = model_tier.resolve_tier(models_doc, role=role_hint, workflow=wf_hint)

    plan_hash = None
    approval_instance = None
    try:
        policy = gate.load_config(gate_root)
        active = gate.active_approvals(gate_root, policy, session_id=parent_cid)
        if active:
            first = active[0]
            if isinstance(first, dict):
                plan_hash = first.get("hash") or first.get("plan_hash")
                approval_instance = first.get("instance_id") or first.get("approval_instance")
            elif isinstance(first, tuple) and first:
                plan_hash = first[0]
    except Exception:
        pass

    parent_head = None
    if tool_name == "swarm" and action == "add" and ws in EDITING_WORKSPACES:
        parent_head = _head_commit(gate_root, GIT_CALL_TIMEOUT)

    script_path = args.get("ScriptPath") if tool_name == "run_workflow" else None
    script_sha256 = None
    if tool_name == "run_workflow":
        if isinstance(args.get("Script"), str):
            script_sha256 = hashlib.sha256(args["Script"].encode("utf-8", "replace")).hexdigest()
        elif isinstance(script_path, str):
            cwd = payload.get("cwd") or gate_root
            resolved = script_path if os.path.isabs(script_path) else os.path.join(cwd, script_path)
            if os.path.isfile(resolved) and not os.path.islink(resolved):
                try:
                    with open(resolved, "rb") as handle:
                        script_sha256 = hashlib.sha256(handle.read()).hexdigest()
                except OSError:
                    pass

    schedule_meta = None
    if tool_name == "schedule":
        raw_prompt = args.get("Prompt") if isinstance(args.get("Prompt"), str) else ""
        redacted = task_track.redact(raw_prompt)[:MAX_PROMPT_SNIPPET]
        schedule_meta = {
            "cron": args.get("CronExpression"),
            "duration_seconds": args.get("DurationSeconds"),
            "max_iterations": args.get("MaxIterations"),
            "is_daemon": bool(args.get("IsDaemon")),
            "timer_condition": args.get("TimerCondition"),
            "prompt_sha256": hashlib.sha256(raw_prompt.encode("utf-8", "replace")).hexdigest() if raw_prompt else None,
            "prompt_preview": redacted,
        }

    mode_st = mode_mod.resolve(gate_root, parent_cid, payload.get("cwd"))
    row = {
        "schema": SPAWN_SCHEMA,
        "schema_version": SPAWN_SCHEMA_VERSION,
        "ts": time.time(),
        "host": "antigravity",
        "mode": mode_st["mode"],
        "episode_id": mode_st.get("episode_id"),
        "parent_conversation_id": parent_cid,
        "step_idx": step_idx,
        "call_id": call.get("id"),
        "tool": tool_name,
        "action": action,
        "worker_names": worker_names,
        "child_conversation_ids": child_ids,
        "workspace": ws,
        "workspace_paths": ws_paths,
        "parent_head": parent_head,
        "model_requested": args.get("model") or args.get("Model"),
        "model_tier": tier,
        "model_source": tier_source,
        "plan_hash": plan_hash,
        "approval_instance": approval_instance,
        "description": args.get("Description") if tool_name == "run_workflow" else None,
        "script_path": script_path,
        "script_sha256": script_sha256,
        "schedule": schedule_meta,
        "status": status,
        "error": str(err_val)[:300] if err_val else None,
    }
    try:
        gate.append_line(os.path.join(gate_root, SPAWNS_FILE), row)
    except OSError:
        pass


def handle_event(action, payload, gate_root, state=None, records=None):
    """Handle Antigravity PreToolUse ('tool') or PostToolUse ('post') guardrails."""
    if not gate_root or not isinstance(payload, dict):
        return {"decision": "allow"} if action == "tool" else {}

    if action == "post":
        _record_spawn(payload, gate_root, records or [])
        return {}

    if action != "tool":
        return {}

    call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tool_name = call.get("name") or ""
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    cwd = args.get("Cwd") or payload.get("cwd") or gate_root
    session_id = payload.get("conversationId") or ""

    mode_st = mode_mod.resolve(gate_root, session_id, cwd)
    ungated = mode_st["mode"] == "explore" and not mode_st["legacy_prefix_required"]
    native_explore = mode_st["mode"] == "explore" and mode_st["source"] in ("session", "parent_session", "repo")
    unsafe_floor = native_explore and mode_st.get("safety_floor") == "unsafe"

    result = {"decision": "allow"}
    if not ungated and tool_name in ("swarm", "run_workflow", "invoke_subagent"):
        result = merge_decisions(result, _check_editing_worker_gate(tool_name, args, cwd, gate_root, session_id))
        if result["decision"] == "deny":
            return result
    if not ungated and tool_name == "swarm" and args.get("action") == "kill":
        result = merge_decisions(result, _check_swarm_kill(args, gate_root))
    if tool_name == "schedule":
        check_runaway = (not ungated) or (native_explore and not unsafe_floor)
        result = merge_decisions(result, _check_schedule(args, gate_root, session_id, check_runaway=check_runaway))
        if result["decision"] == "deny":
            return result
    if not unsafe_floor:
        if tool_name == "run_command":
            result = merge_decisions(
                result,
                _check_destructive_git(args.get("CommandLine") or "", cwd, gate_root, explore_fuse=native_explore),
            )
        result = merge_decisions(
            result,
            _check_data_writes(tool_name, args, cwd, gate_root, raw_only=native_explore),
        )

    if result["decision"] != "deny":
        overwrite, model_err = _maybe_route_swarm_model(tool_name, args, gate_root)
        routed_model = (overwrite or {}).get("model")
        if not ungated and tool_name in ("swarm", "invoke_subagent"):
            h_dec, h_overwrite, shadow_notes = harness.check_spawn_envelope(
                tool_name, args, gate_root, session_id, routed_model=routed_model
            )
            if h_dec:
                result = merge_decisions(result, h_dec)
                if result["decision"] == "deny":
                    return result
            if h_overwrite:
                overwrite = dict(overwrite or {}, **h_overwrite)
            if shadow_notes and isinstance(state, dict):
                queued = state.setdefault("queued_notices", [])
                if isinstance(queued, list):
                    for sn in shadow_notes:
                        queued.append({"system": sn, "user_markdown": sn})
        if overwrite:
            result["overwrite"] = overwrite
        if model_err and isinstance(state, dict):
            note = "lucid-lab: {}".format(model_err)
            if not state.get("models_warning_sent"):
                state["models_warning_sent"] = True
                queued = state.setdefault("queued_notices", [])
                if isinstance(queued, list):
                    queued.append({"system": note, "user_markdown": note})
    return result
