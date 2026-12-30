"""Unified runtime for Lucid Lab hooks and skill scripts.

Provides shared root discovery, session/plugin-root resolution, canonical
four-host event normalization (Claude Code, Codex, OpenCode, Antigravity), and
in-process lifecycle dispatch across gate, loop_guard, resume_run, task_track,
and pre-init `where`.

Stdlib only; Python 3.12+.
"""

import copy
import json
import os
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
STATE_DIR = ".lucid-lab"

if HERE not in sys.path:
    sys.path.insert(0, HERE)

import watchdog  # noqa: E402

HOOK_EVENT = {
    "prompt": "UserPromptSubmit",
    "tool": "PreToolUse",
    "post": "PostToolUse",
    "stop": "Stop",
    "start": "SessionStart",
    "end": "SessionEnd",
}


class Unreadable(Exception):
    """The event cannot be decoded, so the gate did not run; error_output decides what that means."""


def safe_cwd():
    """os.getcwd(), or '/' when the working directory was deleted."""
    try:
        return os.getcwd()
    except OSError:
        return "/"


def resolve_plugin_root(file_path=None, env=None):
    """Locate the lucid-lab root from env vars or by walking up from file_path."""
    environ = os.environ if env is None else env
    for key in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT"):
        val = environ.get(key)
        if isinstance(val, str) and val and os.path.isdir(os.path.join(val, "hooks")):
            return os.path.abspath(val)
    if file_path:
        cur = os.path.abspath(file_path)
        if os.path.isfile(cur):
            cur = os.path.dirname(cur)
        while True:
            if os.path.isdir(os.path.join(cur, "hooks")) and os.path.isdir(os.path.join(cur, "skills")):
                return cur
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    return REPO


def resolve_session_id(event=None, env=None):
    """Resolve the active session id from an event payload or host env variables."""
    if isinstance(event, dict):
        for key in ("session_id", "thread_id", "conversationId", "sessionID"):
            val = event.get(key)
            if isinstance(val, str) and val:
                return val
    environ = os.environ if env is None else env
    for key in ("LL_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        val = environ.get(key)
        if isinstance(val, str) and val:
            return val
    return None


def find_gate_root(cwd, event=None):
    """Nearest ancestor holding .lucid-lab/gate.json from cwd, tool targets, or workspacePaths."""
    def walk(start):
        path = os.path.abspath(start or ".")
        while True:
            if os.path.isfile(os.path.join(path, STATE_DIR, "gate.json")):
                return path
            parent = os.path.dirname(path)
            if parent == path:
                return None
            path = parent

    base = cwd or safe_cwd()
    root = walk(base)
    if root is not None:
        return root
    if isinstance(event, dict):
        import gate_run
        for moved in gate_run.cd_folders(event, base):
            root = walk(moved)
            if root is not None:
                return root
        for target in gate_run.targets(event):
            target = os.path.expanduser(target)
            path = target if os.path.isabs(target) else os.path.join(base, target)
            root = walk(path if os.path.isdir(path) else os.path.dirname(path))
            if root is not None:
                return root
        for workspace in event.get("workspacePaths") if isinstance(event.get("workspacePaths"), list) else []:
            if isinstance(workspace, str) and workspace:
                root = walk(workspace)
                if root is not None:
                    return root
    return None


def find_project_root(cwd):
    """Nearest ancestor below $HOME holding .git, .living, or .lucid-lab."""
    home = os.path.realpath(os.path.expanduser("~"))
    folder = os.path.realpath(cwd or safe_cwd())
    while folder != home and folder != os.path.dirname(folder):
        if (
            os.path.exists(os.path.join(folder, ".git"))
            or os.path.isdir(os.path.join(folder, ".living"))
            or os.path.isdir(os.path.join(folder, STATE_DIR))
        ):
            return folder
        folder = os.path.dirname(folder)
    return None


def find_tracker_root(cwd):
    """The task tracker's root: the nearest .git or .living below $HOME, else the nearest .lucid-lab.

    A .lucid-lab/ nested in a repository must not split the repository's task log."""
    home = os.path.realpath(os.path.expanduser("~"))
    folder = os.path.realpath(cwd or safe_cwd())
    while folder != home and folder != os.path.dirname(folder):
        if os.path.exists(os.path.join(folder, ".git")) or os.path.isdir(os.path.join(folder, ".living")):
            return folder
        folder = os.path.dirname(folder)
    return find_project_root(cwd)


def find_resume_root(cwd, event=None):
    """Locate .lucid-lab/resume.json or a repo where a handoff request is running."""
    path = os.path.abspath(cwd or safe_cwd())
    while True:
        if os.path.isfile(os.path.join(path, STATE_DIR, "resume.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    if isinstance(event, dict):
        data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        cmd = data.get("command") or data.get("cmd") or ""
        import resume_run
        if resume_run.is_request(cmd):
            return find_project_root(cwd) or os.path.abspath(cwd or safe_cwd())
    return None


def _prompt_text(raw):
    if not isinstance(raw, str):
        return ""
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    return match.group(1).strip() if match else raw.strip()


def _opencode_exit_code(response):
    if not isinstance(response, dict):
        return None
    for holder in (response, response.get("metadata"), response.get("output")):
        if isinstance(holder, dict):
            code = holder.get("exit")
            if isinstance(code, int) and not isinstance(code, bool):
                return code
    return None


def normalize_event(raw_event, host=None, action=None):
    """Normalize any host hook payload (Claude, Codex, OpenCode, Antigravity) into canonical vocabulary."""
    event = copy.deepcopy(raw_event) if isinstance(raw_event, dict) else {}
    effective_host = host or event.get("host")
    if effective_host in ("codex", "opencode", "antigravity"):
        event["host"] = effective_host
    sid = resolve_session_id(event, env={})
    if sid and not event.get("session_id"):
        event["session_id"] = sid
    if (action in ("start", "end") or effective_host in ("codex", "opencode", "antigravity")) and not event.get("hook_event_name"):
        event["hook_event_name"] = HOOK_EVENT.get(action, event.get("hook_event_name"))

    # Claude Code Monitor runs a shell command like Bash in the background.
    monitor = event.get("tool_input")
    if event.get("tool_name") == "Monitor" and isinstance(monitor, dict) and isinstance(monitor.get("command"), str):
        event["tool_name"] = "Bash"
        monitor["run_in_background"] = True

    if effective_host == "codex":
        event.setdefault("session_id", event.get("thread_id"))
        tool_name = re.split(r"__|[./]", event.get("tool_name", ""))[-1]
        if tool_name:
            event["tool_name"] = tool_name
        if tool_name in ("exec_command", "shell_command", "shell"):
            data = event.get("tool_input") or {}
            if not isinstance(data, dict):
                raise Unreadable("the Codex tool_input is not an object, so the command cannot be read")
            command = data.get("cmd", data.get("command", ""))
            if isinstance(command, list):
                command = " ".join(shlex.quote(word) for word in command)
            event["tool_name"] = "Bash"
            event["tool_input"] = dict(data, command=command)

    elif effective_host == "opencode":
        data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
        if event.get("tool_input") is not None and not isinstance(event.get("tool_input"), dict):
            raise Unreadable("the OpenCode tool_input is not an object, so the tool call cannot be read")
        name = event.get("tool_name", "")
        if name == "shell":
            event["tool_name"] = "Bash"
            command = data.get("command", data.get("cmd", ""))
            if isinstance(command, list):
                command = " ".join(shlex.quote(word) for word in command)
            event["tool_input"] = dict(data, command=command)
            if data.get("background") is True:
                event["tool_input"]["run_in_background"] = True
        elif name in ("edit", "write"):
            event["tool_name"] = "Write" if name == "write" else "Edit"
            target = data.get("filePath", data.get("path", data.get("file_path", "")))
            if not isinstance(target, str) or not target:
                raise Unreadable("the OpenCode {} call names no file path, so the write cannot be read".format(name))
            event["tool_input"] = dict(data, file_path=target)
        elif name == "patch":
            event["tool_name"] = "apply_patch"
            event["tool_input"] = dict(
                data,
                command=data.get("patchText") or data.get("patch") or data.get("command") or "",
            )
        if event.get("hook_event_name") == "PostToolUse" and event.get("status") == "error":
            event["hook_event_name"] = "PostToolUseFailure"
            error = event.get("error")
            if isinstance(error, dict):
                metadata = error.get("metadata")
                event["tool_response"] = metadata if isinstance(metadata, dict) else {}
                event["error"] = error.get("message") if isinstance(error.get("message"), str) else ""
            elif error is not None:
                event["error"] = str(error)
        if event.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure"):
            code = _opencode_exit_code(event.get("tool_response"))
            if code is not None:
                response = event.get("tool_response")
                event["tool_response"] = dict(response, exit_code=code)
        event.pop("status", None)

    elif effective_host == "antigravity":
        transcript = event.get("transcriptPath")
        if isinstance(transcript, str) and transcript and not event.get("transcript_path"):
            full = os.path.join(os.path.dirname(transcript), "transcript_full.jsonl")
            event["transcript_path"] = full if os.path.isfile(full) else transcript
        if action == "prompt" and "prompt" not in event:
            event["prompt"] = _prompt_text(event.get("lastUserInput") or "")
        if event.get("continuationActive") is True:
            event.setdefault("stop_hook_active", True)
        call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else None
        if call is not None or event.get("tool_name"):
            call = call or {}
            if call.get("args") is not None and not isinstance(call.get("args"), dict):
                raise Unreadable("the Antigravity toolCall.args is not an object, so the tool call cannot be read")
            raw_name = call.get("name") or event.get("tool_name") or ""
            args = call.get("args") if isinstance(call.get("args"), dict) else (
                event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
            )
            step_idx = event.get("stepIdx")
            call_id = call.get("id") or event.get("tool_use_id") or (
                "ag-step-{}".format(step_idx) if isinstance(step_idx, int) and not isinstance(step_idx, bool) else None
            )
            if call_id:
                event["tool_use_id"] = call_id
            if raw_name == "run_command":
                event["tool_name"] = "Bash"
                command = args.get("CommandLine", args.get("command", ""))
                if isinstance(args.get("Cwd"), str) and args["Cwd"]:
                    event["cwd"] = args["Cwd"]
                ti = dict(args, command=command if isinstance(command, str) else "")
                if (
                    args.get("IsDaemon") is True
                    or args.get("Blocking") is False
                    or args.get("run_in_background") is True
                    or (isinstance(event.get("tool_input"), dict) and event["tool_input"].get("run_in_background") is True)
                ):
                    ti["run_in_background"] = True
                event["tool_input"] = ti
            elif raw_name in ("write_file", "write_to_file"):
                target = args.get("Path", args.get("TargetFile", args.get("file_path", "")))
                if not isinstance(target, str) or not target:
                    raise Unreadable("the Antigravity {} call names no file path, so the write cannot be read".format(raw_name))
                event["tool_name"] = "Write"
                event["tool_input"] = dict(args, file_path=target)
            elif raw_name in ("edit_file", "replace_file_content", "multi_replace_file_content"):
                target = args.get("Path", args.get("TargetFile", args.get("file_path", "")))
                if not isinstance(target, str) or not target:
                    raise Unreadable("the Antigravity {} call names no file path, so the write cannot be read".format(raw_name))
                event["tool_name"] = "Edit"
                event["tool_input"] = dict(args, file_path=target)
            elif raw_name == "apply_patch":
                event["tool_name"] = "apply_patch"
                event["tool_input"] = dict(
                    args,
                    command=args.get("command") or args.get("patchText") or args.get("patch") or "",
                )
            elif raw_name in ("read_file", "view_file"):
                target = args.get("Path", args.get("AbsolutePath", args.get("TargetFile", args.get("file_path", ""))))
                event["tool_name"] = "Read"
                event["tool_input"] = dict(args, file_path=target if isinstance(target, str) else "")
        if action == "post" and isinstance(event.get("error"), str) and event["error"].strip():
            event["hook_event_name"] = "PostToolUseFailure"

    return event


def merge_replies(*replies):
    """Combine hook reply dicts (preserving unique systemMessage, additionalContext, ask/force_ask, and block reasons)."""
    sys_msgs = []
    ctx_msgs = []
    block_reasons = []
    hook_event = None
    perm_dec = None
    perm_reasons = []
    perm_rank = {"ask": 1, "force_ask": 2}
    for reply in replies:
        if not isinstance(reply, dict) or not reply:
            continue
        sm = reply.get("systemMessage")
        if isinstance(sm, str) and sm and sm not in sys_msgs:
            sys_msgs.append(sm)
        ho = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
        if ho.get("hookEventName") and not hook_event:
            hook_event = ho["hookEventName"]
        dec = ho.get("permissionDecision")
        if dec == "deny":
            return reply
        if dec in perm_rank:
            reason = ho.get("permissionDecisionReason")
            if perm_dec is None or perm_rank[dec] > perm_rank[perm_dec]:
                perm_dec = dec
                perm_reasons = [reason] if isinstance(reason, str) and reason else []
            elif perm_rank[dec] == perm_rank[perm_dec]:
                if isinstance(reason, str) and reason and reason not in perm_reasons:
                    perm_reasons.append(reason)
        ctx = ho.get("additionalContext")
        if isinstance(ctx, str) and ctx and ctx not in ctx_msgs:
            ctx_msgs.append(ctx)
        if reply.get("decision") == "block" and reply.get("reason"):
            block_reasons.append(reply["reason"])

    out = {}
    if sys_msgs:
        out["systemMessage"] = "\n\n".join(sys_msgs)
    if ctx_msgs or perm_dec:
        ho_out = {"hookEventName": hook_event or ("PreToolUse" if perm_dec else "UserPromptSubmit")}
        if perm_dec:
            ho_out["permissionDecision"] = perm_dec
            if perm_reasons:
                ho_out["permissionDecisionReason"] = "; ".join(perm_reasons)
        if ctx_msgs:
            ho_out["additionalContext"] = "\n\n".join(ctx_msgs)
        out["hookSpecificOutput"] = ho_out
    if block_reasons:
        out["decision"] = "block"
        out["reason"] = "\n\n".join(block_reasons)
    return out


def _pre_init_mode(project_root, norm, deadline=None):
    """Allow read-only `mode status` / `mode preview` (and cleanly refuse switches) without gate.json."""
    prompt = norm.get("prompt") or ""
    import mode as mode_mod
    if not mode_mod.MODE_CMD.match(prompt):
        return None
    return mode_mod.apply_command(
        project_root,
        prompt,
        session_id=norm.get("session_id"),
        config=None,
        host=norm.get("host"),
        deadline=deadline,
    )


def check_safety_fuse(gate_root, norm, host=None):
    """4-host 2-rule catastrophic safety fuse (immutable `data/raw/` and non-`exp/` force-push / hard-reset).

    Disabled ONLY under explicit `mode explore --unsafe`.
    - On `claude`/`codex`/`opencode`: returns canonical PreToolUse `deny` explaining the 2-rule fuse and escape hatches.
    - On `antigravity`: returns canonical PreToolUse `force_ask` so `antigravity.py`/`guardrails.py` emit `force_ask`
      without double-denying.
    """
    if not gate_root or not isinstance(norm, dict):
        return None
    cwd = norm.get("cwd") or safe_cwd()
    sid = norm.get("session_id")
    import guardrails
    import mode as mode_mod

    mode_st = mode_mod.resolve(gate_root, sid, cwd)
    native_explore = mode_st["mode"] == "explore" and mode_st["source"] in ("session", "parent_session", "repo")
    if native_explore and mode_st.get("safety_floor") == "unsafe":
        return None

    tool_name = norm.get("tool_name") or ""
    tool_input = norm.get("tool_input") if isinstance(norm.get("tool_input"), dict) else {}
    effective_host = (host or norm.get("host") or "").lower()

    hits = []
    if tool_name == "Bash":
        cmd = tool_input.get("command") or tool_input.get("cmd") or ""
        if isinstance(cmd, list):
            cmd = " ".join(shlex.quote(str(w)) for w in cmd)
        if isinstance(cmd, str) and cmd.strip():
            git_hit = guardrails.check_destructive_git(cmd, cwd, gate_root, explore_fuse=True)
            if git_hit:
                hits.append(git_hit)
    data_hit = guardrails.check_data_writes(tool_name, tool_input, cwd, gate_root, raw_only=True)
    if data_hit:
        hits.append(data_hit)
    if not hits:
        return None

    reasons = []
    for _dec, msg in hits:
        if msg and msg not in reasons:
            reasons.append(msg)
    joined = "; ".join(reasons)
    if effective_host == "antigravity":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "force_ask",
                "permissionDecisionReason": joined,
            }
        }
    reason = (
        "lucid-lab safety fuse (2-rule catastrophic floor: immutable `data/raw/` and non-`exp/` "
        "force-push/hard-reset): {} "
        "Use an `exp/*` branch for disposable resets/force-pushes, or ask the user to type "
        "`mode explore --unsafe` to disable this floor explicitly. Do not work around this block."
    ).format(joined if joined.endswith(".") else joined + ".")
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _pre_init_where(project_root, norm):
    """Allow typed `where [short|all]` even in repositories without gate.json."""
    prompt = norm.get("prompt") or ""
    if not re.match(r"^\s*where\b", prompt, re.IGNORECASE):
        return None
    import whereami
    verb = whereami.VERB.match(prompt)
    if not verb:
        return None
    mode = (verb.group(1) or "").lower() or None
    cwd = norm.get("cwd") or project_root
    try:
        card = whereami.answer(project_root, cwd, mode, norm.get("session_id"), {}, write=False)
    except Exception as error:
        card = "where: could not build the card ({}: {}).".format(type(error).__name__, error)
    return {"decision": "block", "reason": card}


def _old_plugin_notes():
    """A line for each pre-rename plugin still enabled, as `ll migrate` words it; [] when it cannot be told."""
    try:
        scripts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "init", "scripts")
        if scripts not in sys.path:
            sys.path.append(scripts)
        import migrate

        return ["lucid-lab: " + note for note in migrate._old_plugin_warnings()]
    except Exception:  # advisory only: it must never fail a session start
        return []


def run_lifecycle(action, raw_event, host=None, after=None, deadline=None):
    """Run all Lucid Lab hook subsystems in-process for one event. A caller that passes `after` gets the
    writes to make once it has printed the reply (the loop guard's record of what it reported)."""
    if action not in ("start", "prompt", "tool", "post", "stop", "end"):
        return {}
    try:
        return _dispatch(action, raw_event, host, after, deadline=deadline)
    except (ValueError, TypeError, AttributeError) as error:
        # gate_run retries these three on the raw payload, which skips on_error; Unreadable reaches on_error.
        raise Unreadable("the {} event could not be handled ({}: {})".format(
            action, type(error).__name__, error)) from error


def find_living_root(cwd, deadline=None):
    """Return (repo_root, is_symlink) if cwd is inside a git repository with a `.living` directory, else (None, False)."""
    base = cwd or safe_cwd()
    if not os.path.isdir(base):
        return None, False
    try:
        res = subprocess.run(
            ["git", "-C", base, "rev-parse", "--show-toplevel"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=watchdog.remaining(deadline, 3.0),
        )
        if res.returncode != 0:
            return None, False
        repo_root = res.stdout.rstrip("\n")
    except (OSError, subprocess.SubprocessError):
        return None, False
    living = os.path.join(repo_root, ".living")
    if os.path.islink(living):
        return (repo_root, True) if os.path.isdir(living) else (None, False)
    if os.path.isdir(living):
        return repo_root, False
    return None, False


def _living_hooks_for(action, norm):
    """Map (action, normalized tool_name) to absorbed skills/core/hooks/*.sh scripts."""
    tool = norm.get("tool_name") or ""
    if action == "start":
        return ["mycelium-health.sh"]
    if action == "tool":
        if tool in ("Bash", "apply_patch", "Write", "Edit", "MultiEdit", "NotebookEdit"):
            return ["mycelium-io-observer.sh"]
        return []
    if action == "post":
        if tool == "Bash":
            return ["mycelium-post-action.sh", "mycelium-data-tracker.sh"]
        if tool in ("apply_patch", "Write", "Edit", "MultiEdit", "NotebookEdit"):
            return ["mycelium-activity-tracker.sh", "mycelium-io-observer.sh"]
        return []
    if action == "stop":
        return ["mycelium-stop-check.sh"]
    return []


def _mycelium_hook_host(host):
    """Resolve MYCELIUM_HOOK_HOST contract for absorbed skills/core/hooks/ scripts."""
    if host == "codex":
        return "codex"
    if host == "opencode":
        return "opencode"
    existing = os.environ.get("MYCELIUM_HOOK_HOST")
    if existing in ("codex", "claude", "antigravity-ide", "antigravity-app", "antigravity-cli"):
        return existing
    return "claude"


def dispatch_living_hooks(action, norm, living_root, is_symlink=False, host=None, deadline=None):
    """Run absorbed skills/core/hooks/ scripts for a `.living/` repository inside run_lifecycle."""
    if is_symlink:
        if action == "start":
            reason = (
                ".living is itself a symlink. Mycelium does not keep lifecycle state in a tree "
                "that holds symlinks, so session tracking is off until it is removed or moved out of .living/."
            )
            return {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": "MYCELIUM WARNING: Session lifecycle tracking is off for this session: " + reason,
                }
            }
        return {}
    scripts = _living_hooks_for(action, norm)
    if not scripts:
        return {}
    plugin_root = resolve_plugin_root()
    hooks_dir = os.path.join(plugin_root, "skills", "core", "hooks")
    env = dict(os.environ)
    env["MYCELIUM_HOOK_HOST"] = _mycelium_hook_host(host)
    env["MYCELIUM_PLUGIN_ROOT"] = plugin_root
    payload_text = json.dumps(norm)
    cap = 15.0 if action == "stop" else 8.0
    replies = []
    for name in scripts:
        if watchdog.expired(deadline, reserve=1.0):
            break
        script = os.path.join(hooks_dir, name)
        if not (os.path.isfile(script) and os.access(script, os.X_OK)):
            continue
        try:
            proc = subprocess.run(
                [script],
                input=payload_text,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                cwd=living_root,
                env=env,
                timeout=watchdog.remaining(deadline, cap),
            )
        except (OSError, subprocess.SubprocessError):
            continue
        out = (proc.stdout or "").strip()
        if not out:
            continue
        try:
            parsed = json.loads(out)
        except ValueError:
            continue
        if isinstance(parsed, dict) and parsed:
            replies.append(parsed)
    return merge_replies(*replies) if replies else {}


def _load_hooks_harness():
    """Import hooks/harness.py even if another module named `harness` (e.g. tests/e2e/harness.py) is in sys.modules."""
    mod = sys.modules.get("harness")
    if mod is not None and hasattr(mod, "check_write_scope"):
        return mod
    cached = sys.modules.get("lucid_lab_hooks_harness")
    if cached is not None:
        return cached
    import importlib.util
    spec = importlib.util.spec_from_file_location("lucid_lab_hooks_harness", os.path.join(HERE, "harness.py"))
    loaded = importlib.util.module_from_spec(spec)
    sys.modules["lucid_lab_hooks_harness"] = loaded
    spec.loader.exec_module(loaded)
    return loaded


_NON_CRITICAL_POST_STOP = ("loop guard", "companions", "task tracker", "living hooks")


def _dispatch(action, raw_event, host, after=None, deadline=None):
    norm = normalize_event(raw_event, host=host, action=action)
    cwd = norm.get("cwd") or safe_cwd()
    gate_root = find_gate_root(cwd, norm)
    project_root = find_project_root(cwd)
    resume_root = find_resume_root(cwd, norm)

    if not any((gate_root, project_root, resume_root)):
        return {}

    import companions
    import gate
    import loop_guard
    import mode as mode_mod
    import resume_run
    import task_track

    sid = norm.get("session_id")
    mode_st = mode_mod.resolve(gate_root, sid, cwd) if gate_root else mode_mod.default_state(sid)
    ungated = bool(gate_root and mode_st["mode"] == "explore" and not mode_st["legacy_prefix_required"])

    # On Codex the task tracker is off, but its log stays write-protected.
    tracker_root = None
    if project_root and (norm.get("host") != "codex" or action == "tool"):
        tracker_root = find_tracker_root(cwd)

    effective_host = host or norm.get("host")
    living_root, living_symlink = None, False
    if (
        not ungated
        and effective_host != "antigravity"
        and action in ("start", "tool", "post", "stop")
        and project_root
        and (os.path.isdir(os.path.join(project_root, ".living")) or os.path.islink(os.path.join(project_root, ".living")))
    ):
        cand_root, cand_symlink = (
            find_living_root(cwd, deadline=deadline) if deadline is not None else find_living_root(cwd)
        )
        if cand_root and not mode_mod.is_ungated(cand_root, sid, cwd):
            living_root, living_symlink = cand_root, cand_symlink

    # The gate goes first, then harness/fuse/goal_bridge, loop guard, companions, handoff-resume, task tracker, and living hooks.
    tool_after = [] if action == "tool" else None
    step_after = tool_after if action == "tool" else after
    steps = []
    if gate_root and action == "start":
        steps.append(("companions", lambda: companions.handle_event("start", norm, gate_root, deadline=deadline)))
    if gate_root and action in ("prompt", "tool", "post", "stop"):
        if action == "tool":
            steps.append(("gate", lambda: gate.handle_event("tool", norm, gate_root, after=tool_after, deadline=deadline)))
        else:
            steps.append(("gate", lambda: gate.handle_event(action, norm, gate_root, deadline=deadline)))
        if action == "tool":
            import goal_bridge
            harness_mod = _load_hooks_harness()
            steps.append(("harness", lambda: harness_mod.check_write_scope(gate_root, norm)))
            steps.append(("safety fuse", lambda: check_safety_fuse(gate_root, norm, effective_host)))
            if not ungated:
                steps.append(("goal bridge", lambda: goal_bridge.check_tool(norm, gate_root, sid, canonical=True)))
                steps.append(("step breakpoint", lambda: goal_bridge.check_chained_breakpoint(gate_root, norm)))
        if action == "post" and not ungated:
            import goal_bridge
            steps.append(("step breakpoint", lambda: goal_bridge.check_step_breakpoint(gate_root, sid, norm)))
        if action in ("tool", "stop"):
            steps.append(("loop guard", lambda: loop_guard.handle_event(action, norm, gate_root, step_after, deadline=deadline)))
        steps.append(("companions", lambda: companions.handle_event(action, norm, gate_root, step_after, deadline=deadline)))
    elif project_root and action == "prompt":
        steps.append(("mode", lambda: _pre_init_mode(project_root, norm, deadline=deadline)))
        steps.append(("where", lambda: _pre_init_where(project_root, norm)))
    if resume_root and action in ("prompt", "post", "stop"):
        steps.append(("handoff-resume", lambda: resume_run.handle_event(action, norm)))
    if tracker_root:
        name = "pre" if action == "tool" else action
        steps.append(("task tracker", lambda: task_track.handle_event(name, norm, tracker_root, deadline=deadline)))
    if living_root:
        steps.append(("living hooks", (
            (lambda: dispatch_living_hooks(action, norm, living_root, living_symlink, host=effective_host, deadline=deadline))
            if deadline is not None else
            (lambda: dispatch_living_hooks(action, norm, living_root, living_symlink, host=effective_host))
        )))

    replies = []
    for label, step in steps:
        if action in ("post", "stop") and label in _NON_CRITICAL_POST_STOP and watchdog.expired(deadline, reserve=1.0):
            continue
        try:
            reply = step()
        except BaseException as error:
            # The watchdog's Overrun must not discard an earlier block. With no block it goes on to
            # error_output, which applies on_error.
            if type(error).__name__ != "Overrun" or not any(r.get("decision") == "block" for r in replies):
                raise
            note = "{}; the {} check did not finish".format(error, label)
            if gate_root:  # journal it for verify; error_output's own message says the gate did not run
                import gate_run
                gate_run.error_output(action, note, cwd, norm, norm.get("host"), gate_root)
            replies.append({"systemMessage": "lucid-lab: {}.".format(note)})
            break
        if not reply:
            continue
        if action == "prompt" and reply.get("decision") == "block":
            return reply
        if action == "tool" and (reply.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny":
            return reply
        replies.append(reply)
    if action == "tool" and tool_after:
        if after is not None:
            after.extend(tool_after)
        else:
            for fn in tool_after:
                fn()
    if action == "start":
        reply = merge_replies(*replies) if replies else {}
        import gate_run
        import mode as mode_mod
        ours = (gate_root or os.path.isdir(os.path.join(project_root or "", ".living"))
                or gate_run.event_root(norm, gate_run.LEGACY_DIR))
        notes = []
        if gate_root:
            banner = mode_mod.session_banner(gate_root, norm.get("session_id"), host=norm.get("host"))
            if banner:
                notes.append(banner)
        if ours:
            notes.extend(_old_plugin_notes())
        if notes:
            reply["systemMessage"] = "\n".join(filter(None, [reply.get("systemMessage"), *notes]))
        return reply
    if action == "end":
        return replies[0] if replies else {}
    return merge_replies(*replies)
