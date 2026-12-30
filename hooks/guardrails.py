"""Antigravity PreToolUse guardrails, shared 4-host safety-fuse checks, and PostToolUse spawn provenance recorder.

PreToolUse rules (strict precedence: deny > force_ask > ask > allow):
  - deny editing workers (`workspace: "share"|"branch"`) on gated repos without an approved plan
    (`swarm`, `run_workflow` AST scan, defensive `invoke_subagent`).
  - force_ask on `swarm(action="kill")` when unlanded commits, dirty worktree, unlanded ephemeral
    receipts, or indeterminate share/branch workspace state exists (<= 4 s cumulative git cap).
  - destructive git commands (P0 + P1 rules in separate constant tables, reusing loop_guard.git_calls),
    exported via `check_destructive_git(command, cwd, gate_root, explore_fuse=False)` for all 4 hosts.
  - writes under `data/` (or `data/raw/` when `raw_only=True`), exported via
    `check_data_writes(tool_name, args, cwd, gate_root, raw_only=False)` for all 4 hosts.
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
import shlex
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
import shellwords  # noqa: E402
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
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "write",
    "edit",
    "patch",
)
SHELL_TOOLS = (
    "run_command",
    "Bash",
    "Monitor",
    "shell",
    "exec_command",
    "shell_command",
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
INPLACE_SCRIPT_RE = re.compile(r"^(?:sed|gsed|perl|gawk)$")
INLINE_INTERP_RE = re.compile(r"^(?:python[\d.]*t?|pypy[\d.]*|Rscript|R|perl|node|ruby)$")
INLINE_EXTRA_WRITE_RE = re.compile(
    r"""\b(?:to_csv|to_parquet|to_excel|to_json|to_pickle|to_feather|to_hdf|write_h5ad|write_parquet|write_csv|write_tsv)\s*\("""
    r"""|\b(?:np\.save(?:z|z_compressed|txt)?|torch\.save|joblib\.dump)\s*\("""
    r"""|\b(?:fs\.)?(?:writeFile(?:Sync)?|appendFile(?:Sync)?|unlink(?:Sync)?|rm(?:Sync)?|rmdir(?:Sync)?|rename(?:Sync)?|truncate(?:Sync)?|copyFile(?:Sync)?|createWriteStream)\s*\("""
    r"""|\bFile\.(?:write|delete|unlink|truncate)\b|\bFileUtils\.|\bFile\.open\s*\([^)]*,\s*['"][^'"]*[wax+]"""
    r"""|\b(?:unlink|rename|sysopen)\b|\bopen\s*\([^,)]*,\s*['"]\s*>>?"""
)
OUTPUT_REDIRECT_OPS = frozenset({">", ">>", ">|", "&>", "<>"})
INPUT_REDIRECT_OPS = frozenset({"<", "<<", "<<-", "<<<"})
TARGET_DIR_TOOLS = frozenset({"cp", "mv", "ln", "install"})
DESTRUCTIVE_ANCESTOR_TOOLS = frozenset({"rm", "rmdir", "mv", "shred", "unlink"})
WRITE_LAST_VALUE_OPTS = {
    "cp": frozenset({"-S", "--suffix", "--backup", "--preserve", "--no-preserve", "--reflink", "--sparse"}),
    "ln": frozenset({"-S", "--suffix", "--backup"}),
    "install": frozenset({"-g", "--group", "-m", "--mode", "-o", "--owner", "-S", "--suffix", "-Z", "--context"}),
    "rsync": frozenset({
        "-e", "--rsh", "--exclude", "--exclude-from", "--include", "--include-from", "--filter", "-f",
        "--files-from", "--bwlimit", "--chmod", "--chown", "--log-file", "--temp-dir", "-T",
        "--backup-dir", "--suffix", "--compare-dest", "--copy-dest", "--link-dest", "--timeout",
        "--port", "--address", "--max-size", "--min-size", "--block-size", "-B",
    }),
    "scp": frozenset({"-c", "-F", "-i", "-J", "-l", "-o", "-P", "-S"}),
}
GIT_PUSH_VALUE_OPTIONS = frozenset({"--repo", "-o", "--push-option", "--receive-pack", "--exec"})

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
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value, True
        if node.value is None:
            return None, True
        return None, False
    if isinstance(node, ast.Name):
        if node.id in env_map:
            return env_map[node.id], True
        return None, False
    if isinstance(node, ast.JoinedStr):
        static = "".join(
            part.value for part in node.values if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
        return (static if static else None), False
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
            return None, True
    return None, False


def _is_agent_expr(node, agent_names):
    if isinstance(node, ast.Name) and node.id in agent_names:
        return True
    if isinstance(node, ast.Attribute) and node.attr == "agent":
        return True
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "agent"
    ):
        return True
    return False


def _collect_agent_aliases(tree):
    """Collect local aliases pointing to `agent` (imports and assignments)."""
    names = {"agent"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "agent":
                    names.add(alias.asname or alias.name)
    for _ in range(4):
        before = len(names)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and _is_agent_expr(node.value, names):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        names.add(tgt.id)
            elif isinstance(node, ast.AnnAssign) and node.value is not None and _is_agent_expr(node.value, names):
                if isinstance(node.target, ast.Name):
                    names.add(node.target.id)
        if len(names) == before:
            break
    return names


def scan_workflow_agents(args, cwd):
    """Statically scan `run_workflow` script for `agent(...)` calls, aliases, and `**kwargs`.

    Returns `(agents, editing_workspaces, unresolved_count, error_message_or_none)` where each
    entry in `agents` is a dict `{role, prompt, model, model_resolved, workspace, workspace_resolved, has_kwargs}`.
    """
    script_text = args.get("Script") if isinstance(args, dict) else None
    script_path = args.get("ScriptPath") if isinstance(args, dict) else None
    workflow_args = args.get("Args") if isinstance(args, dict) and isinstance(args.get("Args"), dict) else {}
    source = None
    if isinstance(script_text, str) and script_text.strip():
        if len(script_text.encode("utf-8", "replace")) > MAX_SCRIPT_BYTES:
            return [], [], 0, "inline run_workflow Script exceeds 256 KB static scan limit"
        source = script_text
    elif isinstance(script_path, str) and script_path.strip():
        resolved = script_path if os.path.isabs(script_path) else os.path.join(cwd, script_path)
        if not os.path.isfile(resolved) or os.path.islink(resolved):
            return [], [], 0, "cannot read run_workflow ScriptPath {!r} to verify workspace mode".format(script_path)
        try:
            if os.path.getsize(resolved) > MAX_SCRIPT_BYTES:
                return [], [], 0, "run_workflow ScriptPath exceeds 256 KB static scan limit"
            with open(resolved, encoding="utf-8") as handle:
                source = handle.read()
        except OSError as exc:
            return [], [], 0, "cannot read run_workflow ScriptPath {!r}: {}".format(script_path, exc)
    else:
        return [], [], 0, None

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [], [], 0, "cannot parse run_workflow Script for workspace check: {}".format(exc)

    agent_names = _collect_agent_aliases(tree)
    env_map = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val, ok = _resolve_ast_value(node.value, env_map, workflow_args)
            if ok and isinstance(val, str):
                env_map[node.targets[0].id] = val

    agents = []
    editing = set()
    unresolved = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not _is_agent_expr(node.func, agent_names):
            continue

        has_kwargs = any(kw.arg is None for kw in node.keywords)
        kw_map = {kw.arg: kw.value for kw in node.keywords if kw.arg is not None}

        # Positional signature: agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None)
        prompt_node = kw_map.get("prompt", node.args[0] if len(node.args) >= 1 else None)
        role_node = kw_map.get("role", node.args[2] if len(node.args) >= 3 else None)
        ws_node = kw_map.get("workspace", node.args[4] if len(node.args) >= 5 else None)
        model_node = kw_map.get("model", node.args[5] if len(node.args) >= 6 else None)

        prompt_val, _p_ok = _resolve_ast_value(prompt_node, env_map, workflow_args) if prompt_node is not None else (None, True)
        role_val, _r_ok = _resolve_ast_value(role_node, env_map, workflow_args) if role_node is not None else (None, True)

        if ws_node is not None:
            ws_val, ws_ok = _resolve_ast_value(ws_node, env_map, workflow_args)
            if ws_ok and ws_val is None:
                ws_val = "inherit"
        else:
            ws_val = "inherit" if not has_kwargs else None
            ws_ok = not has_kwargs

        if model_node is not None:
            model_val, model_ok = _resolve_ast_value(model_node, env_map, workflow_args)
        else:
            model_val = None
            model_ok = not has_kwargs

        if has_kwargs or not ws_ok:
            unresolved += 1
        elif isinstance(ws_val, str) and ws_val in EDITING_WORKSPACES:
            editing.add(ws_val)

        agents.append({
            "role": role_val if isinstance(role_val, str) else None,
            "prompt": prompt_val if isinstance(prompt_val, str) else None,
            "model": model_val if isinstance(model_val, str) else None,
            "model_resolved": bool(model_ok and not has_kwargs),
            "workspace": ws_val if isinstance(ws_val, str) else None,
            "workspace_resolved": bool(ws_ok and not has_kwargs),
            "has_kwargs": has_kwargs,
        })
    return agents, sorted(editing), unresolved, None


def scan_workflow_workspaces(args, cwd):
    """Backward-compatible wrapper: return (editing_workspaces, unresolved_dynamic_count, error_message_or_none)."""
    _agents, editing, unresolved, err = scan_workflow_agents(args, cwd)
    return editing, unresolved, err


def _check_approved_plan(gate_root, session_id):
    """Return (ok_bool, deny_reason_or_none)."""
    policy = gate.load_config(gate_root)
    approvals = gate.active_approvals(gate_root, policy, session_id=session_id)
    if approvals is None:
        return False, gate.scan_timeout_message(gate_root)
    if not approvals:
        return False, None
    return True, None


def _check_editing_worker_gate(tool_name, args, cwd, gate_root, session_id, workflow_scan=None):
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
        if workflow_scan is not None:
            _agents, editing, unresolved, scan_err = workflow_scan
        else:
            _agents, editing, unresolved, scan_err = scan_workflow_agents(args, cwd)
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
                "run_workflow passes a dynamic workspace value or **kwargs that cannot be verified statically "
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


def _run_git_rc_capped(git_args, timeout_sec):
    """Run git with capped timeout; return exit code or None on timeout/OS error."""
    if timeout_sec <= 0.05:
        return None
    try:
        proc = subprocess.run(
            ["git"] + list(git_args),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=min(GIT_CALL_TIMEOUT, timeout_sec),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.returncode


def _head_commit(repo_path, timeout_sec):
    out = _run_git_capped(["-C", repo_path, "rev-parse", "HEAD"], timeout_sec)
    return out.strip() if out and out.strip() else None


def _receipt_identity(row):
    """Stable deduplication key for comparing ephemeral workspace receipts against parent repo receipts."""
    if not isinstance(row, dict):
        return None
    aid = row.get("attempt_id")
    if isinstance(aid, str) and aid:
        return ("attempt", aid)
    cid = row.get("call_id")
    if isinstance(cid, str) and cid:
        return ("call", str(row.get("session_id") or ""), cid)
    return ("raw", json.dumps(row, sort_keys=True))


def _check_swarm_kill(args, gate_root):
    if not gate_root or args.get("action") != "kill":
        return None
    target = args.get("name")
    if not isinstance(target, str) or not target:
        return None

    spawns = _read_tail_jsonl(os.path.join(gate_root, SPAWNS_FILE))
    active = []
    killed = set()
    for rec in spawns:
        if rec.get("tool") != "swarm":
            continue
        names = rec.get("worker_names") if isinstance(rec.get("worker_names"), list) else []
        action = rec.get("action")
        if action == "kill":
            killed.update(names)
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

    deadline = time.monotonic() + KILL_GIT_BUDGET_SECONDS
    reasons = []
    current_head_cache = None
    parent_receipt_path = os.path.join(gate_root, ".lucid-lab", "receipts.jsonl")
    parent_receipt_keys = None

    for rec, alive_names in matched:
        ws = rec.get("workspace") or "inherit"
        if ws == "inherit":
            # Inherit workers operate directly in gate_root; killing them never deletes a workspace or its receipts.
            continue

        ws_paths = [p for p in (rec.get("workspace_paths") or []) if isinstance(p, str) and p]
        if not ws_paths:
            reasons.append(
                "cannot verify whether {} workspace for worker {!r} has unlanded edits".format(
                    ws, ",".join(alive_names)
                )
            )
            continue

        if current_head_cache is None:
            current_head_cache = _head_commit(gate_root, deadline - time.monotonic())
        current_head = current_head_cache
        base_head = rec.get("parent_head")

        for wp in ws_paths:
            if not os.path.isdir(wp):
                reasons.append("recorded {} workspace {!r} is missing on disk".format(ws, wp))
                continue

            # 1. Compare ephemeral workspace receipts against gate_root receipts.
            ephemeral_receipt_path = os.path.join(wp, ".lucid-lab", "receipts.jsonl")
            if os.path.isfile(ephemeral_receipt_path) and not os.path.islink(ephemeral_receipt_path):
                same_file = False
                if os.path.isfile(parent_receipt_path):
                    try:
                        same_file = os.path.samefile(ephemeral_receipt_path, parent_receipt_path)
                    except OSError:
                        same_file = False
                if not same_file:
                    if parent_receipt_keys is None:
                        parent_receipt_keys = {
                            _receipt_identity(r) for r in _read_tail_jsonl(parent_receipt_path)
                        }
                    ephemeral_rows = _read_tail_jsonl(ephemeral_receipt_path)
                    unlanded_receipts = [
                        r for r in ephemeral_rows if _receipt_identity(r) not in parent_receipt_keys
                    ]
                    if unlanded_receipts:
                        reasons.append(
                            "worker {!r} has {} unlanded receipt(s) in {!r}".format(
                                ",".join(alive_names), len(unlanded_receipts), wp
                            )
                        )

            # 2. Check dirty working tree (ignoring `.lucid-lab/` runtime state, whose receipts are checked above).
            status_out = _run_git_capped(["-C", wp, "status", "--porcelain"], deadline - time.monotonic())
            if status_out is None:
                reasons.append("git status check timed out or failed for {!r}".format(wp))
            else:
                dirty_lines = []
                for line in status_out.splitlines():
                    if len(line) < 4:
                        continue
                    rel = line[3:].strip().strip('"').split(" -> ")[-1]
                    if rel == ".lucid-lab" or rel.startswith(".lucid-lab/"):
                        continue
                    dirty_lines.append(rel)
                if dirty_lines:
                    reasons.append("worker {!r} has uncommitted changes in {!r}".format(",".join(alive_names), wp))

            # 3. Check whether worker HEAD is already landed (ancestor of current gate_root HEAD).
            worker_head = _head_commit(wp, deadline - time.monotonic())
            if worker_head is None:
                reasons.append("git HEAD check timed out or failed for {!r}".format(wp))
                continue
            if base_head and worker_head == base_head:
                continue
            if current_head:
                if worker_head == current_head:
                    continue
                rc = _run_git_rc_capped(
                    ["-C", gate_root, "merge-base", "--is-ancestor", worker_head, current_head],
                    deadline - time.monotonic(),
                )
                if rc == 0:
                    continue
                if rc is None:
                    reasons.append("git merge-base check timed out or failed for {!r}".format(wp))
                    continue
                # Worker HEAD is not an ancestor of current gate_root HEAD -> count ahead commits if possible.
                rev_ref = current_head
                rev_out = _run_git_capped(
                    ["-C", wp, "rev-list", "--count", "HEAD", "--not", rev_ref],
                    deadline - time.monotonic(),
                )
                if rev_out is None and base_head:
                    rev_out = _run_git_capped(
                        ["-C", wp, "rev-list", "--count", "HEAD", "--not", base_head],
                        deadline - time.monotonic(),
                    )
                if rev_out is not None:
                    try:
                        ahead = int(rev_out.strip())
                    except ValueError:
                        ahead = 1
                    reasons.append(
                        "worker {!r} has {} unlanded commit(s) in {!r}".format(
                            ",".join(alive_names), max(1, ahead), wp
                        )
                    )
                else:
                    reasons.append("worker {!r} has unlanded commit(s) in {!r}".format(",".join(alive_names), wp))
            elif base_head:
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


def _branch_at(where, git_dir):
    if git_dir:
        return loop_guard.current_branch(where, git_dir)
    return mode_mod.current_branch(where) or loop_guard.current_branch(where)


def _parse_git_push(rest):
    """Parse `git push` options (skipping value options) and positionals."""
    flags = set()
    positional = []
    has_repo_opt = False
    i = 0
    after_dd = False
    while i < len(rest):
        w = rest[i]
        if after_dd:
            positional.append(w)
            i += 1
            continue
        if w == "--":
            after_dd = True
            i += 1
            continue
        if w in GIT_PUSH_VALUE_OPTIONS:
            flags.add(w)
            if w == "--repo":
                has_repo_opt = True
            i += 2
            continue
        if w.startswith("--"):
            opt_name = w.split("=", 1)[0]
            flags.add(w)
            flags.add(opt_name)
            if opt_name == "--repo":
                has_repo_opt = True
            i += 1
            continue
        if w.startswith("-") and len(w) > 1:
            if w.startswith("-o") and len(w) > 2:
                flags.add("-o")
            else:
                flags.add(w)
            i += 1
            continue
        positional.append(w)
        i += 1
    return flags, positional, has_repo_opt


def _normalize_push_branch(ref, where, git_dir):
    if not ref:
        return None
    if ref in ("HEAD", "@"):
        return _branch_at(where, git_dir)
    if ref.startswith("refs/heads/"):
        return ref[len("refs/heads/"):]
    return ref


def _extract_push_dest_branches(positional, has_repo_opt, where, git_dir, only_forced=False):
    """Extract target branch names from `git push` positionals (falling back to current branch)."""
    if has_repo_opt:
        refspecs = list(positional)
    elif not positional:
        refspecs = []
    elif len(positional) == 1:
        tok = positional[0]
        if (
            tok.startswith("+")
            or ":" in tok
            or tok.startswith("refs/")
            or tok in PROTECTED_BRANCHES
            or _is_disposable_explore_branch(tok)
        ):
            refspecs = [tok]
        else:
            refspecs = []
    else:
        if positional[0].startswith("+") or ":" in positional[0]:
            refspecs = list(positional)
        else:
            refspecs = list(positional[1:])

    if only_forced:
        refspecs = [spec for spec in refspecs if spec.startswith("+") and len(spec) > 1]

    if not refspecs:
        return [_branch_at(where, git_dir)]

    branches = []
    for spec in refspecs:
        cleaned = spec[1:] if spec.startswith("+") else spec
        if ":" in cleaned:
            _src, dst = cleaned.split(":", 1)
            branches.append(_normalize_push_branch(dst, where, git_dir))
        else:
            branches.append(_normalize_push_branch(cleaned, where, git_dir))
    return branches


def check_destructive_git(command, cwd, gate_root, explore_fuse=False):
    """Check shell command for destructive git operations across all 4 hosts.

    Returns `(decision, reason)` (where `decision` is `"force_ask"` or `"ask"`), or `None` when allowed.
    """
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
                branch = _branch_at(where, git_dir)
                if not _is_disposable_explore_branch(branch):
                    matched_rules.append(GIT_P0_MAP["reset_hard"])
            else:
                matched_rules.append(GIT_P0_MAP["reset_hard"])
        elif real_sub == "push":
            flags, positional, has_repo_opt = _parse_git_push(real_rest)
            is_dry = "--dry-run" in flags or any(
                w.startswith("-") and not w.startswith("--") and "n" in w[1:]
                for w in flags
            )
            if not is_dry:
                has_short_f = any(
                    w.startswith("-") and not w.startswith("--") and "f" in w[1:]
                    for w in flags
                )
                has_force = ("--force" in flags) or has_short_f
                has_plus_ref = any(w.startswith("+") and len(w) > 1 for w in positional)
                has_lease = "--force-with-lease" in flags
                has_all_or_mirror = bool(flags & {"--all", "--mirror", "--tags"})

                lease_refs = []
                for w in flags:
                    if w.startswith("--force-with-lease="):
                        spec = w.split("=", 1)[1]
                        ref_part = spec.split(":", 1)[0]
                        if ref_part:
                            lease_refs.append(_normalize_push_branch(ref_part, where, git_dir))

                if explore_fuse:
                    if has_force or has_plus_ref or has_lease:
                        only_forced = has_plus_ref and not has_force and not has_lease
                        dests = _extract_push_dest_branches(
                            positional, has_repo_opt, where, git_dir, only_forced=only_forced
                        )
                        if lease_refs:
                            dests = list(dests) + lease_refs
                        all_disposable = (
                            not has_all_or_mirror
                            and bool(dests)
                            and all(_is_disposable_explore_branch(b) for b in dests)
                        )
                        if not all_disposable:
                            if has_lease and not (has_force or has_plus_ref):
                                matched_rules.append((
                                    "force_ask",
                                    "git push --force-with-lease targeting non-exp/ branch can overwrite shared history",
                                ))
                            else:
                                matched_rules.append(GIT_P0_MAP["push_force"])
                else:
                    if has_force or has_plus_ref:
                        matched_rules.append(GIT_P0_MAP["push_force"])
                    elif has_lease:
                        dests = _extract_push_dest_branches(positional, has_repo_opt, where, git_dir, only_forced=False)
                        if lease_refs:
                            dests = list(dests) + lease_refs
                        if has_all_or_mirror or any(b in PROTECTED_BRANCHES for b in dests):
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
                if "." in after or "./" in after:
                    matched_rules.append(GIT_P1_MAP["checkout_dot"])
            else:
                co_pos = []
                ci = 0
                while ci < len(real_rest):
                    cw = real_rest[ci]
                    if cw in ("-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"):
                        ci += 2
                        continue
                    if not cw.startswith("-"):
                        co_pos.append(cw)
                    ci += 1
                if "." in co_pos or "./" in co_pos:
                    matched_rules.append(GIT_P1_MAP["checkout_dot"])
        elif not explore_fuse and real_sub == "restore":
            positional = [w for w in real_rest if w != "--" and not w.startswith("-")]
            if "." in positional or "./" in positional:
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
    if not best:
        return None
    return best["decision"], best.get("reason") or ""


def _check_destructive_git(command, cwd, gate_root, explore_fuse=False):
    hit = check_destructive_git(command, cwd, gate_root, explore_fuse=explore_fuse)
    return {"decision": hit[0], "reason": hit[1]} if hit else None


def _is_under_data(target, cwd, gate_root, ancestor_destructive=False):
    if not isinstance(target, str) or not target.strip():
        return None
    cleaned = target.strip().strip("'\"")
    if not cleaned:
        return None
    data_dir = os.path.realpath(os.path.join(gate_root, "data"))
    resolved = os.path.realpath(os.path.join(cwd, shellwords.expand_user(cwd, cleaned)))
    if resolved == data_dir or resolved.startswith(data_dir + os.sep):
        raw_dir = os.path.join(data_dir, "raw")
        if resolved == raw_dir or resolved.startswith(raw_dir + os.sep):
            return "data/raw"
        if ancestor_destructive and resolved == data_dir:
            return "data/raw"
        return "data"
    return None


def _file_tool_targets(base_tool, args):
    if base_tool in ("apply_patch", "patch"):
        targets = []
        for key in ("command", "patchText", "patch", "Patch", "content", "input"):
            patch_text = args.get(key)
            if isinstance(patch_text, str) and patch_text:
                for hit in PATCH_FILE_RE.findall(patch_text):
                    if hit not in targets:
                        targets.append(hit)
        return targets
    targets = []
    for key in ("Path", "TargetFile", "file_path", "filePath", "path", "notebook_path"):
        val = args.get(key)
        if isinstance(val, str) and val.strip():
            targets.append(val)
    return targets


def _strip_redirections(words):
    """Split a tokenized segment into `(clean_words, output_redirect_targets)`."""
    clean = []
    out_targets = []
    i = 0
    n = len(words)
    while i < n:
        tok = words[i]
        is_op = not isinstance(tok, shellwords.Word)
        if is_op and tok in OUTPUT_REDIRECT_OPS:
            if clean and clean[-1].isdigit() and len(clean[-1]) == 1 and (len(clean) >= 3 or tok == "&>"):
                clean.pop()
            if tok == "&>" and i + 1 < n and not isinstance(words[i + 1], shellwords.Word) and words[i + 1] == ">":
                i += 1
            if i + 1 < n:
                out_targets.append(words[i + 1])
                i += 2
            else:
                i += 1
            continue
        if is_op and tok in INPUT_REDIRECT_OPS:
            if clean and clean[-1].isdigit() and len(clean[-1]) == 1 and len(clean) >= 3:
                clean.pop()
            i += 2 if i + 1 < n else 1
            continue
        if is_op and (tok.startswith(">&") or tok.startswith("<&")):
            if clean and clean[-1].isdigit() and len(clean[-1]) == 1:
                clean.pop()
            i += 1
            continue
        clean.append(tok)
        i += 1
    return clean, out_targets


def _extract_target_directory(exe, rest):
    """Extract `-t DIR`/`-tDIR`/`--target-directory=DIR`/`--target-directory DIR` targets."""
    found = []
    allow_short_t = exe in TARGET_DIR_TOOLS
    i = 0
    while i < len(rest):
        w = rest[i]
        if w == "--":
            break
        if w == "--target-directory" and i + 1 < len(rest):
            found.append(rest[i + 1])
            i += 2
            continue
        if w.startswith("--target-directory="):
            found.append(w.split("=", 1)[1])
            i += 1
            continue
        if allow_short_t and w.startswith("-") and not w.startswith("--") and "t" in w[1:]:
            t_idx = w.find("t", 1)
            attached = w[t_idx + 1 :]
            if attached:
                found.append(attached)
                i += 1
            elif i + 1 < len(rest):
                found.append(rest[i + 1])
                i += 2
            else:
                i += 1
            continue
        i += 1
    return found


def _extract_inline_code(exe, rest):
    """Return list of inline code strings passed via `-c` (python) or `-e`/`--eval` (R/perl/node/ruby)."""
    codes = []
    is_python = exe.startswith("python") or exe.startswith("pypy")
    i = 0
    while i < len(rest):
        w = rest[i]
        if w == "--":
            break
        if is_python:
            if w == "-c" and i + 1 < len(rest):
                codes.append(rest[i + 1])
                i += 2
                continue
            if w.startswith("-c") and len(w) > 2:
                codes.append(w[2:])
                i += 1
                continue
        else:
            if w in ("-e", "--eval") and i + 1 < len(rest):
                codes.append(rest[i + 1])
                i += 2
                continue
            if w.startswith("--eval="):
                codes.append(w.split("=", 1)[1])
                i += 1
                continue
            if w.startswith("-e") and len(w) > 2:
                codes.append(w[2:])
                i += 1
                continue
            if exe == "perl" and w.startswith("-") and not w.startswith("--") and "e" in w[1:]:
                idx = w.find("e", 1)
                if w[idx + 1 :]:
                    codes.append(w[idx + 1 :])
                    i += 1
                elif i + 1 < len(rest):
                    codes.append(rest[i + 1])
                    i += 2
                else:
                    i += 1
                continue
        i += 1
    return codes


def _code_has_write_primitive(code):
    return bool(gate.WRITE_CODE.search(code) or INLINE_EXTRA_WRITE_RE.search(code))


def _check_tar_writes(rest, folder, gate_root, matches_fn):
    """Check `tar` extraction (`-x`/`-C`) and archive creation (`-c`/`-f`) targeting data/."""
    extracting = False
    creating = False
    listing = False
    chdir_target = None
    archive_file = None

    i = 0
    # Old-style tar flags without leading dash (e.g. `tar xzf a.tar.gz -C dir` or `tar czf out.tar.gz src`)
    if rest and not rest[0].startswith("-") and re.fullmatch(r"[A-Za-z]+", rest[0]):
        old = rest[0]
        if "x" in old:
            extracting = True
        if "c" in old or "r" in old or "u" in old:
            creating = True
        if "t" in old:
            listing = True
        i = 1
        if "f" in old and i < len(rest):
            archive_file = rest[i]
            i += 1

    while i < len(rest):
        w = rest[i]
        if w == "--":
            break
        if w in ("-C", "--directory") and i + 1 < len(rest):
            chdir_target = rest[i + 1]
            i += 2
            continue
        if w.startswith("--directory="):
            chdir_target = w.split("=", 1)[1]
            i += 1
            continue
        if w.startswith("-C") and len(w) > 2:
            chdir_target = w[2:]
            i += 1
            continue
        if w in ("-f", "--file") and i + 1 < len(rest):
            archive_file = rest[i + 1]
            i += 2
            continue
        if w.startswith("--file="):
            archive_file = w.split("=", 1)[1]
            i += 1
            continue
        if w in ("--extract", "--get"):
            extracting = True
        elif w in ("--create", "--append", "--update"):
            creating = True
        elif w == "--list":
            listing = True
        elif w.startswith("-") and not w.startswith("--"):
            flags = w[1:]
            if "x" in flags:
                extracting = True
            if any(ch in flags for ch in ("c", "r", "u")):
                creating = True
            if "t" in flags:
                listing = True
            if "C" in flags:
                c_idx = flags.find("C")
                if flags[c_idx + 1 :]:
                    chdir_target = flags[c_idx + 1 :]
                elif i + 1 < len(rest):
                    chdir_target = rest[i + 1]
                    i += 1
            if "f" in flags:
                f_idx = flags.find("f")
                if flags[f_idx + 1 :]:
                    archive_file = flags[f_idx + 1 :]
                elif i + 1 < len(rest):
                    archive_file = rest[i + 1]
                    i += 1
        i += 1

    if extracting and not listing:
        dest = chdir_target if chdir_target is not None else "."
        hit = _is_under_data(dest, folder, gate_root)
        if matches_fn(hit):
            return (
                "force_ask",
                "tar extracts into {}/ ({}); confirm explicitly.".format(hit, chdir_target or folder),
            )
    if creating and archive_file:
        hit = _is_under_data(archive_file, folder, gate_root)
        if matches_fn(hit):
            return (
                "force_ask",
                "tar writes archive under {}/ ({}); confirm explicitly.".format(hit, archive_file),
            )
    return None


def _check_unzip_writes(rest, folder, gate_root, matches_fn):
    """Check `unzip` extraction (`-d DIR` or cwd) targeting data/."""
    read_only = False
    dest_dir = None
    i = 0
    while i < len(rest):
        w = rest[i]
        if w == "--":
            break
        if w == "-d" and i + 1 < len(rest):
            dest_dir = rest[i + 1]
            i += 2
            continue
        if w.startswith("-d") and len(w) > 2:
            dest_dir = w[2:]
            i += 1
            continue
        if w.startswith("-") and not w.startswith("--"):
            if any(ch in w[1:] for ch in ("l", "Z", "t", "p", "c", "v")):
                read_only = True
        i += 1
    if read_only:
        return None
    dest = dest_dir if dest_dir is not None else "."
    hit = _is_under_data(dest, folder, gate_root)
    if matches_fn(hit):
        return (
            "force_ask",
            "unzip extracts into {}/ ({}); confirm explicitly.".format(hit, dest_dir or folder),
        )
    return None


def _check_simple_command_data_write(words, folder, gate_root, raw_only, depth=0):
    """Check one already-redirect-stripped command word list for writes under data/ (or data/raw/)."""
    if not words:
        return None
    def _matches(hit):
        return (hit == "data/raw") if raw_only else bool(hit)

    exe = os.path.basename(words[0])
    rest = words[1:]

    # 1. `dd of=...`
    if exe == "dd":
        for arg in rest:
            if arg.startswith("of="):
                dest = arg[3:]
                hit = _is_under_data(dest, folder, gate_root)
                if _matches(hit):
                    return (
                        "force_ask",
                        "dd writes to {}/ ({}); confirm explicitly.".format(hit, dest),
                    )
        return None

    # 2. `find <paths> -delete` and `-exec`/`-execdir`/`-ok`/`-okdir`
    if exe == "find":
        search_paths = []
        i = 0
        while i < len(rest):
            w = rest[i]
            if w in ("-H", "-L", "-P"):
                i += 1
                continue
            if w == "-D" and i + 1 < len(rest):
                i += 2
                continue
            if w.startswith("-O"):
                i += 1
                continue
            if w.startswith("-") or w in ("(", ")", "!", ","):
                break
            search_paths.append(w)
            i += 1
        if not search_paths:
            search_paths = ["."]

        if "-delete" in rest:
            for sp in search_paths:
                hit = _is_under_data(sp, folder, gate_root, ancestor_destructive=True)
                if _matches(hit):
                    return (
                        "force_ask",
                        "find -delete targets {}/ ({}); confirm explicitly.".format(hit, sp),
                    )

        if depth < 2:
            j = i
            while j < len(rest):
                if rest[j] in ("-exec", "-execdir", "-ok", "-okdir"):
                    action_flag = rest[j]
                    k = j + 1
                    sub = []
                    while k < len(rest) and rest[k] not in (";", "+"):
                        sub.append(rest[k])
                        k += 1
                    if sub:
                        for sp in search_paths:
                            sub_folder = os.path.normpath(os.path.join(folder, sp)) if action_flag.endswith("dir") else folder
                            expanded = [tok.replace("{}", sp) for tok in sub]
                            hit = _check_simple_command_data_write(expanded, sub_folder, gate_root, raw_only, depth + 1)
                            if hit:
                                return hit
                            # If `find data/raw -exec sh -c 'rm "$1"' _ {} \;`, check inner shell commands against sp.
                            sub_exe = os.path.basename(expanded[0])
                            if sub_exe in shellwords.SHELLS and _matches(_is_under_data(sp, folder, gate_root, ancestor_destructive=True)):
                                for si, sw in enumerate(expanded[1:], 1):
                                    if shellwords.SHELL_C.match(sw) and si + 1 < len(expanded):
                                        body = expanded[si + 1]
                                        for inner_words, inner_folder, _e in loop_guard.simple_commands(body, sub_folder):
                                            clean_inner, inner_redirs = _strip_redirections(inner_words)
                                            if inner_redirs:
                                                return (
                                                    "force_ask",
                                                    "find {} runs shell redirection on {}/ ({}); confirm explicitly.".format(
                                                        action_flag, _is_under_data(sp, folder, gate_root, ancestor_destructive=True), sp
                                                    ),
                                                )
                                            if clean_inner and (
                                                os.path.basename(clean_inner[0]) in (gate.WRITE_ALL | gate.WRITE_LAST | {"dd"})
                                                or INPLACE_SCRIPT_RE.match(os.path.basename(clean_inner[0]))
                                            ):
                                                return (
                                                    "force_ask",
                                                    "find {} invokes writer `{}` on {}/ ({}); confirm explicitly.".format(
                                                        action_flag, os.path.basename(clean_inner[0]),
                                                        _is_under_data(sp, folder, gate_root, ancestor_destructive=True), sp,
                                                    ),
                                                )
                                        break
                    j = k + 1
                    continue
                j += 1
        return None

    # 3. `tar -C DIR` / `tar -czf` and `unzip -d DIR`
    if exe == "tar":
        return _check_tar_writes(rest, folder, gate_root, _matches)
    if exe == "unzip":
        return _check_unzip_writes(rest, folder, gate_root, _matches)

    # 4. `WRITE_ALL` (`rm`, `mv`, `touch`, `truncate`, `tee`, etc.) + `-t`/`--target-directory`
    if exe in gate.WRITE_ALL:
        anc = exe in DESTRUCTIVE_ANCESTOR_TOOLS
        for tdir in _extract_target_directory(exe, rest):
            hit = _is_under_data(tdir, folder, gate_root, ancestor_destructive=anc)
            if _matches(hit):
                return (
                    "force_ask",
                    "{} targets {}/ ({}); confirm explicitly.".format(exe, hit, tdir),
                )
        for arg in rest:
            if arg.startswith("-"):
                continue
            hit = _is_under_data(arg, folder, gate_root, ancestor_destructive=anc)
            if _matches(hit):
                return (
                    "force_ask",
                    "{} targets {}/ ({}); confirm explicitly.".format(exe, hit, arg),
                )
        return None

    # 5. `WRITE_LAST` (`cp`, `ln`, `install`, `rsync`, `scp`) + `-t`/`--target-directory`
    if exe in gate.WRITE_LAST:
        tdirs = _extract_target_directory(exe, rest)
        for tdir in tdirs:
            hit = _is_under_data(tdir, folder, gate_root)
            if _matches(hit):
                return (
                    "force_ask",
                    "{} writes to {}/ ({}); confirm explicitly.".format(exe, hit, tdir),
                )
        if not tdirs:
            val_opts = WRITE_LAST_VALUE_OPTS.get(exe, ())
            non_opts = []
            wi = 0
            after_dd = False
            while wi < len(rest):
                w = rest[wi]
                if after_dd:
                    non_opts.append(w)
                    wi += 1
                    continue
                if w == "--":
                    after_dd = True
                    wi += 1
                    continue
                if w in val_opts:
                    wi += 2
                    continue
                if w.startswith("-"):
                    wi += 1
                    continue
                non_opts.append(w)
                wi += 1
            if len(non_opts) >= 2:
                dest = non_opts[-1]
                hit = _is_under_data(dest, folder, gate_root)
                if _matches(hit):
                    return (
                        "force_ask",
                        "{} writes to {}/ ({}); confirm explicitly.".format(exe, hit, dest),
                    )
        return None

    # 6. In-place script editors (`sed -i`, `perl -pi`, `gawk -i inplace`)
    if INPLACE_SCRIPT_RE.match(exe):
        is_inplace = any(
            w == "-i"
            or w == "--in-place"
            or w.startswith("--in-place=")
            or (w.startswith("-") and not w.startswith("--") and "i" in w[1:])
            for w in rest
        )
        if is_inplace:
            skip_next = False
            for arg in rest:
                if skip_next:
                    skip_next = False
                    continue
                if arg in ("-e", "-f", "--expression", "--file"):
                    skip_next = True
                    continue
                if arg.startswith("-"):
                    continue
                hit = _is_under_data(arg, folder, gate_root)
                if _matches(hit):
                    return (
                        "force_ask",
                        "{} -i modifies {}/ ({}) in place; confirm explicitly.".format(exe, hit, arg),
                    )
        # Fall through for `perl -e` inline code check below if not `-i`.

    # 7. Inline interpreters (`python*`, `Rscript`, `R`, `perl`, `node`, `ruby` `-c`/`-e`)
    if INLINE_INTERP_RE.match(exe):
        codes = _extract_inline_code(exe, rest)
        for code in codes:
            if not _code_has_write_primitive(code):
                continue
            folder_hit = _is_under_data(".", folder, gate_root)
            if _matches(folder_hit):
                return (
                    "force_ask",
                    "Inline {} write runs inside {}/ ({}); confirm explicitly.".format(exe, folder_hit, folder),
                )
            candidates = []
            for m in re.finditer(r"""(['"])([^'"\n]+)\1""", code):
                val = m.group(2)
                if val and val not in candidates:
                    candidates.append(val)
            for tok in shellwords.PATHLIKE.findall(code):
                if ("/" in tok or tok == "data") and tok not in candidates:
                    candidates.append(tok)
            for cand in candidates:
                hit = _is_under_data(cand, folder, gate_root)
                if _matches(hit):
                    return (
                        "force_ask",
                        "Inline {} code writes under {}/ ({}); confirm explicitly.".format(exe, hit, cand),
                    )
        return None

    # 8. `git checkout` / `git restore` modifying data/
    if exe == "git":
        joined = " ".join(shlex.quote(w) for w in words)
        for where, _gdir, sub, grest, _inline in loop_guard.git_calls(joined, folder):
            if sub in ("checkout", "restore"):
                paths = (
                    grest[grest.index("--") + 1 :]
                    if "--" in grest
                    else [w for w in grest if not w.startswith("-")]
                )
                for arg in paths:
                    hit = _is_under_data(arg, where, gate_root)
                    if _matches(hit):
                        return (
                            "force_ask",
                            "git {} modifies {}/ ({}); confirm explicitly.".format(sub, hit, arg),
                        )
    return None


def check_data_writes(tool_name, args, cwd, gate_root, raw_only=False):
    """Check file tools and shell commands for writes under `data/` (or `data/raw/` when `raw_only=True`).

    Shared by Antigravity (`guardrails.py`) and all 4 hosts (`runtime.py`).
    Returns `(decision, reason)` or `None`.
    """
    if not gate_root:
        return None
    args = args if isinstance(args, dict) else {}
    eff_cwd = (args.get("Cwd") if isinstance(args.get("Cwd"), str) and args.get("Cwd") else None) or cwd or gate_root
    base_tool = tool_name.split("__")[-1].split(".")[-1] if isinstance(tool_name, str) else ""

    def _matches(hit):
        return (hit == "data/raw") if raw_only else bool(hit)

    if base_tool in EDIT_FILE_TOOLS:
        for target in _file_tool_targets(base_tool, args):
            hit = _is_under_data(target, eff_cwd, gate_root)
            if _matches(hit):
                return (
                    "force_ask",
                    "Write under {}/ ({}) requires explicit confirmation.".format(hit, target),
                )
        return None

    if base_tool not in SHELL_TOOLS:
        return None

    command = args.get("CommandLine")
    if command is None:
        command = args.get("command")
    if command is None:
        command = args.get("cmd")
    if isinstance(command, list):
        command = " ".join(shlex.quote(str(w)) for w in command)
    if not isinstance(command, str) or not command.strip():
        return None

    # Walk every segment (including Word.subs, sh -c, heredocs, cd/pushd, env -C) via loop_guard.simple_commands.
    for words, folder, _env in loop_guard.simple_commands(command, eff_cwd):
        if not words:
            continue
        clean_words, out_redirects = _strip_redirections(words)

        # 1. Segment-aware shell redirections (> / >> / >| / &> / <>).
        for dest in out_redirects:
            if not isinstance(dest, str) or dest.startswith("&") or dest in ("/dev/null", "/dev/stdout", "/dev/stderr"):
                continue
            hit = _is_under_data(dest, folder, gate_root)
            if _matches(hit):
                return (
                    "force_ask",
                    "Shell redirection writes under {}/ ({}); confirm explicitly.".format(hit, dest),
                )

        # 2. Mutating shell commands.
        hit = _check_simple_command_data_write(clean_words, folder, gate_root, raw_only)
        if hit:
            return hit

    return None


def _check_data_writes(tool_name, args, cwd, gate_root, raw_only=False):
    hit = check_data_writes(tool_name, args, cwd, gate_root, raw_only=raw_only)
    return {"decision": hit[0], "reason": hit[1]} if hit else None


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


_WF_HEADER_RE = re.compile(r"^\s*#\s*workflow\s*:\s*([A-Za-z0-9_.-]+)\s*$", re.IGNORECASE | re.MULTILINE)


def _derive_workflow_hint(args, cwd, models_doc):
    """Derive a dotted workflow key (matching `models_doc["workflows"]`) from `run_workflow` args.

    Precedence:
      1. Explicit `args.get("Workflow")` (e.g. `"arena.harvester"`)
      2. `# workflow: <key>` comment header in inline `Script` or `ScriptPath` file (first 20 lines)
      3. `Path(ScriptPath).stem` matched against keys or prefixes in `models_doc["workflows"]`
    Returns None when no structured key can be derived (never passes a raw filesystem path).
    """
    explicit = args.get("Workflow")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()

    head_text = None
    if isinstance(args.get("Script"), str) and args["Script"].strip():
        head_text = "\n".join(args["Script"].splitlines()[:20])
    elif isinstance(args.get("ScriptPath"), str) and args["ScriptPath"].strip():
        script_path = args["ScriptPath"]
        resolved = script_path if os.path.isabs(script_path) else os.path.join(cwd, script_path)
        if os.path.isfile(resolved) and not os.path.islink(resolved):
            try:
                with open(resolved, encoding="utf-8", errors="replace") as handle:
                    head_text = "".join(handle.readline() for _ in range(20))
            except OSError:
                head_text = None
    if head_text:
        m = _WF_HEADER_RE.search(head_text)
        if m:
            return m.group(1)

    script_path = args.get("ScriptPath")
    if isinstance(script_path, str) and script_path.strip():
        stem = os.path.splitext(os.path.basename(script_path.strip()))[0]
        workflows = models_doc.get("workflows") if isinstance(models_doc, dict) and isinstance(models_doc.get("workflows"), dict) else {}
        if stem:
            for cand in (stem, stem.replace("-", "_"), stem.replace("_", "."), stem.replace("-", ".")):
                if cand in workflows:
                    return cand
            prefixes = {k.split(".", 1)[0] for k in workflows if "." in k}
            for cand in (stem, stem.replace("-", "_")):
                if cand in prefixes:
                    return cand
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
    wf_cwd = payload.get("cwd") or gate_root
    wf_hint = _derive_workflow_hint(args, wf_cwd, models_doc) if tool_name == "run_workflow" else None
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

    workflow_scan = None
    if not ungated and tool_name == "run_workflow":
        workflow_scan = scan_workflow_agents(args, cwd)

    result = {"decision": "allow"}
    if not ungated and tool_name in ("swarm", "run_workflow", "invoke_subagent"):
        result = merge_decisions(
            result,
            _check_editing_worker_gate(tool_name, args, cwd, gate_root, session_id, workflow_scan=workflow_scan),
        )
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
        if not ungated and tool_name in ("swarm", "invoke_subagent", "run_workflow"):
            wf_agents = workflow_scan[0] if workflow_scan is not None else None
            wf_err = workflow_scan[3] if workflow_scan is not None else None
            h_dec, h_overwrite, shadow_notes = harness.check_spawn_envelope(
                tool_name,
                args,
                gate_root,
                session_id,
                routed_model=routed_model,
                workflow_agents=wf_agents,
                call_id=call.get("id"),
                workflow_scan_error=wf_err,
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
