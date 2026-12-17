"""Unified Antigravity lifecycle hook adapter (CLI `agy`, App, and IDE).

Translates Antigravity's protojson hook events (`SessionStart`, `PreInvocation`,
`PreToolUse`, `PostToolUse`, `PostInvocation`, `Stop`) into Mycelium Extra's
approval gate, loop guard, handoff-resume, and task tracker, and forwards
`.living/` repositories to Mycelium's `antigravity_hooks.py`.

Usage: antigravity.py SessionStart|PreInvocation|PreToolUse|PostToolUse|PostInvocation|Stop
"""

import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
STATE_DIR = ".mycelium-extra"
MAX_TRANSCRIPT_BYTES = 8 * 1024 * 1024
LIMITS = {
    "SessionStart": 8,
    "PreInvocation": 12,
    "PreToolUse": 12,
    "PostToolUse": 21,
    "PostInvocation": 30,
    "Stop": 40,
}
EVENT_TO_GATE = {
    "SessionStart": "prompt",
    "PreInvocation": "prompt",
    "PreToolUse": "tool",
    "PostToolUse": "post",
    "PostInvocation": "stop",
    "Stop": "stop",
}
PROFILE_ROOTS = (
    ("antigravity-cli", (".gemini", "antigravity-cli", "brain"), (".gemini", "antigravity-cli", "conversations")),
    ("antigravity-app", (".gemini", "antigravity", "brain"), (".gemini", "antigravity", "conversations")),
    ("antigravity-ide", (".gemini", "antigravity-ide", "brain"), None),
)
EVENT_CACHE = {}


def safe_cwd():
    try:
        return os.getcwd()
    except OSError:
        return "/"


class Overrun(BaseException):
    pass


def limit_seconds(event_name):
    try:
        scale = max(1.0, float(os.environ.get("MYCELIUM_EXTRA_TEST_HOOK_SCALE", "1")))
    except ValueError:
        scale = 1.0
    return int(math.ceil(LIMITS.get(event_name, 15) * scale))


def arm_watchdog(event_name):
    if not hasattr(signal, "SIGALRM") or event_name not in LIMITS:
        return

    seconds = limit_seconds(event_name)

    def expire(signum, frame):
        raise Overrun("the {} hook ran past {} s and was stopped".format(event_name, seconds))

    signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)


def make_system_step(system_text="", user_md=None):
    inner = {"systemMessage": system_text}
    if isinstance(user_md, str) and user_md:
        inner["metadata"] = {"user_markdown": user_md}
    return {"systemMessage": inner}


def format_user_md(text):
    if not isinstance(text, str) or not text:
        return None
    card_markers = ("mycelium-extra \u00b7", "\u25b6 approve", "where:", "freeze ", "---|---")
    if any(marker in text for marker in card_markers):
        return "```text\n{}\n```".format(text.rstrip())
    return text


def translate_error_reply(event_name, reply):
    if not isinstance(reply, dict) or not reply:
        return {"decision": "allow"} if event_name == "PreToolUse" else {}
    hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
    if event_name == "PreToolUse":
        if hook_out.get("permissionDecision") == "deny":
            return {"decision": "deny", "reason": hook_out.get("permissionDecisionReason") or reply.get("systemMessage") or ""}
        return {"decision": "allow"}
    msg = reply.get("systemMessage") or ""
    if event_name in ("SessionStart", "PreInvocation", "PostInvocation") and msg:
        return {"injectSteps": [make_system_step(system_text=msg, user_md=msg)]}
    return {}


def find_gate_root(payload):
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import gate_run
    if isinstance(payload, dict):
        return gate_run.event_root(payload)
    return gate_run.find_root(safe_cwd())


def on_error_reply(event_name, error, payload, gate_root=None):
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import gate_run
    if gate_root is None:
        gate_root = find_gate_root(payload)
    if gate_root is None:
        return {"decision": "allow"} if event_name == "PreToolUse" else {}
    cwd = (payload.get("cwd") if isinstance(payload, dict) else None) or safe_cwd()
    raw = gate_run.error_output(
        EVENT_TO_GATE.get(event_name, "tool"),
        error,
        cwd,
        payload if isinstance(payload, dict) else None,
        host="antigravity",
        root=gate_root,
    )
    return translate_error_reply(event_name, raw)


def primary_cwd(payload):
    if isinstance(payload, dict):
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd and os.path.isdir(cwd):
            return cwd
        for wp in payload.get("workspacePaths") if isinstance(payload.get("workspacePaths"), list) else []:
            if isinstance(wp, str) and wp and os.path.isdir(wp):
                return wp
        if isinstance(cwd, str) and cwd:
            return cwd
    return safe_cwd()


def find_resume_root(cwd, payload):
    path = os.path.abspath(cwd or ".")
    while True:
        if os.path.isfile(os.path.join(path, STATE_DIR, "resume.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    cmd = args.get("CommandLine") or ""
    if "resume_run.py" in cmd and " request" in cmd:
        return os.path.abspath(cwd or ".")
    return None


def find_tracker_root(cwd):
    home = os.path.realpath(os.path.expanduser("~"))
    folder = os.path.realpath(cwd or ".")
    while folder != home and folder != os.path.dirname(folder):
        if os.path.exists(os.path.join(folder, ".git")) or os.path.isdir(os.path.join(folder, ".living")):
            return folder
        folder = os.path.dirname(folder)
    return None


def find_living_roots(payload, cwd):
    candidates = []
    for p in (payload.get("workspacePaths") if isinstance(payload.get("workspacePaths"), list) else []):
        if isinstance(p, str) and p:
            candidates.append(p)
    if not candidates and cwd:
        candidates.append(cwd)
    roots = []
    seen = set()
    for raw in candidates:
        if not os.path.isdir(raw):
            continue
        try:
            res = subprocess.run(
                ["git", "-C", raw, "rev-parse", "--show-toplevel"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                universal_newlines=True,
                timeout=5,
            )
            if res.returncode != 0:
                continue
            root = res.stdout.rstrip("\n")
        except (OSError, subprocess.SubprocessError):
            continue
        living = os.path.join(root, ".living")
        if os.path.isdir(living) and not os.path.islink(living) and root not in seen:
            seen.add(root)
            roots.append(root)
    return roots


def detect_native_profile(payload):
    home = os.path.realpath(os.path.expanduser("~"))
    cid = payload.get("conversationId")
    if not isinstance(cid, str) or not cid:
        return None, None
    for path_key in ("transcriptPath", "artifactDirectoryPath"):
        raw = payload.get(path_key)
        if not isinstance(raw, str) or not raw:
            continue
        real = os.path.realpath(raw)
        for profile_name, native_parts, store_parts in PROFILE_ROOTS:
            expected_prefix = os.path.realpath(os.path.join(home, *(native_parts + (cid,))))
            if real == expected_prefix or real.startswith(expected_prefix + os.sep):
                return profile_name, store_parts
    return None, None


def read_transcript_records(transcript_path):
    if not isinstance(transcript_path, str) or not transcript_path:
        return []
    full_path = os.path.join(os.path.dirname(transcript_path), "transcript_full.jsonl")
    target = full_path if os.path.isfile(full_path) and not os.path.islink(full_path) else transcript_path
    if not os.path.isfile(target) or os.path.islink(target):
        return []
    try:
        with open(target, "rb") as handle:
            length = handle.seek(0, 2)
            offset = max(0, length - MAX_TRANSCRIPT_BYTES)
            handle.seek(offset)
            if offset:
                handle.readline()
            raw = handle.read(MAX_TRANSCRIPT_BYTES)
    except OSError:
        return []
    records = []
    for line in raw.splitlines():
        try:
            rec = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(rec, dict):
            records.append(rec)
    return records


def clean_user_prompt(payload, explicit_record=None):
    raw = payload.get("lastUserInput")
    if not isinstance(raw, str) or not raw.strip():
        raw = explicit_record.get("content") if isinstance(explicit_record, dict) else ""
    if not isinstance(raw, str):
        return ""
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    return match.group(1).strip() if match else raw.strip()


def extract_command_output(content):
    if not isinstance(content, str):
        return ""
    marker = "\nCommand output:\n"
    if marker in content:
        return content.split(marker, 1)[1]
    return content


def safe_id(cid):
    return re.sub(r"[^\w-]", "_", str(cid or "default"))[:80]


def adapter_state_path(payload, gate_root, tracker_root, resume_root, cid):
    art_dir = payload.get("artifactDirectoryPath")
    if isinstance(art_dir, str) and art_dir:
        return os.path.join(art_dir, "scratch", ".mx_antigravity.json")
    root = gate_root or resume_root
    if root or (tracker_root and os.path.isdir(os.path.join(tracker_root, STATE_DIR))):
        base = root or tracker_root
        return os.path.join(base, STATE_DIR, "pending", ".ag-{}.json".format(safe_id(cid)))
    return None


def load_state(path):
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    if not path:
        return
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".mx_ag.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass


def queue_notice(state, system_text="", user_md=None):
    if not system_text and not user_md:
        return
    queued = state.setdefault("queued_notices", [])
    queued.append({"system": system_text or "", "user_markdown": user_md or ""})


def drain_notices(state):
    steps = []
    for item in state.pop("queued_notices", []) or []:
        if not isinstance(item, dict):
            continue
        sys_txt = item.get("system") or ""
        user_md = item.get("user_markdown") or None
        if sys_txt or user_md:
            steps.append(make_system_step(system_text=sys_txt, user_md=user_md))
    return steps


def run_json_hook(cmd, payload, timeout=15):
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    out = (proc.stdout or "").strip()
    if not out:
        return {}
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def loops_mode(gate_root):
    if not gate_root:
        return "off"
    try:
        with open(os.path.join(gate_root, STATE_DIR, "gate.json"), encoding="utf-8") as handle:
            val = json.load(handle).get("loops", "off")
        return val if val in ("warn", "block") else "off"
    except (OSError, ValueError, AttributeError):
        return "off"


def resolve_post_command_evidence(payload, records, native_profile, store_parts):
    """Attach verified exit_code / background / output from transcript or read-only conversation store."""
    if isinstance(payload.get("error"), str) and payload["error"].strip():
        return
    step_idx = payload.get("stepIdx")
    if not isinstance(step_idx, int) or isinstance(step_idx, bool):
        return
    call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    if args.get("IsDaemon") is True or args.get("Blocking") is False:
        return
    rec = None
    for item in records:
        if item.get("step_index") == step_idx:
            rec = item
            break
    if rec is not None:
        if rec.get("status") == "RUNNING":
            new_args = dict(args, run_in_background=True)
            payload["toolCall"] = dict(call, args=new_args)
            return
        code = rec.get("exit_code")
        if rec.get("status") == "DONE" and isinstance(code, int) and not isinstance(code, bool):
            output = extract_command_output(rec.get("content", ""))
            payload["tool_response"] = {"exit_code": code, "stdout": output, "output": output}
            return
    if store_parts and call.get("name") == "run_command" and isinstance(args.get("CommandLine"), str):
        cid = payload.get("conversationId")
        if not isinstance(cid, str) or not cid:
            return
        db_path = os.path.join(os.path.expanduser("~"), *(store_parts + (cid + ".db",)))
        if not os.path.isfile(db_path):
            return
        scripts_dir = os.path.join(REPO, "mycelium", "skills", "core", "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        try:
            import antigravity_app_store as app_store
            found = app_store.command(cid, step_idx, args["CommandLine"], root=store_parts)
            code = found.get("exit_code")
            if isinstance(code, int) and not isinstance(code, bool):
                payload["tool_response"] = {"exit_code": code}
            if isinstance(found.get("cwd"), str) and found["cwd"] and os.path.isdir(found["cwd"]):
                payload["cwd"] = found["cwd"]
        except Exception as exc:
            if type(exc).__name__ == "Pending":
                new_args = dict(args, run_in_background=True)
                payload["toolCall"] = dict(call, args=new_args)


def forward_mycelium_hook(event_name, payload, native_profile, state_path):
    script = os.path.join(REPO, "mycelium", "skills", "core", "scripts", "antigravity_hooks.py")
    if not os.path.isfile(script):
        return {}
    env = dict(os.environ)
    if state_path:
        pybin = os.path.join(os.path.dirname(state_path), ".mx_pybin")
        os.makedirs(pybin, exist_ok=True)
        shim = os.path.join(pybin, "python3")
        if not os.path.exists(shim):
            try:
                os.symlink(sys.executable, shim)
            except OSError:
                pass
        env["PATH"] = pybin + os.pathsep + env.get("PATH", "")
    try:
        proc = subprocess.run(
            [sys.executable, script, "--host", native_profile, event_name],
            input=json.dumps(payload),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            env=env,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    out = (proc.stdout or "").strip()
    if not out:
        return {}
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def reply_texts(reply):
    if not isinstance(reply, dict) or not reply:
        return "", ""
    sys_msg = reply.get("systemMessage") or ""
    hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
    add_ctx = hook_out.get("additionalContext") or ""
    return sys_msg, add_ctx


def dispatch_event(event_name, payload):
    cwd = primary_cwd(payload)
    cid = payload.get("conversationId") or ""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import gate_run

    gate_root = gate_run.event_root(dict(payload, cwd=cwd))
    resume_root = find_resume_root(cwd, payload)
    tracker_root = find_tracker_root(cwd)
    living_roots = find_living_roots(payload, cwd)
    native_profile, store_parts = detect_native_profile(payload)
    has_mycelium = bool(living_roots and native_profile)

    if not any((gate_root, resume_root, tracker_root, has_mycelium)):
        return {"decision": "allow"} if event_name == "PreToolUse" else {}

    state_file = adapter_state_path(payload, gate_root, tracker_root, resume_root, cid)
    state = load_state(state_file)
    records = read_transcript_records(payload.get("transcriptPath"))

    if event_name == "SessionStart":
        steps = []
        if tracker_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "task_track.py"), "start"],
                {"cwd": cwd, "session_id": cid},
                timeout=8,
            )
            sys_msg, add_ctx = reply_texts(reply)
            if add_ctx or sys_msg:
                steps.append(make_system_step(system_text=add_ctx or sys_msg, user_md=sys_msg or None))
        return {"injectSteps": steps} if steps else {}

    if event_name == "PreInvocation":
        steps = drain_notices(state)
        explicit_inputs = [
            r for r in records if r.get("source") == "USER_EXPLICIT" and r.get("type") == "USER_INPUT"
        ]
        inv_num = payload.get("invocationNum", 0)
        prompt_text = ""
        should_run_prompt = False
        if inv_num == 0:
            if records:
                if explicit_inputs:
                    user_step = explicit_inputs[-1].get("step_index")
                    if user_step is not None and state.get("last_user_step") != user_step:
                        state["last_user_step"] = user_step
                        state["last_stop_step"] = None
                        state["pending_stop_block"] = None
                        prompt_text = clean_user_prompt(payload, explicit_inputs[-1])
                        should_run_prompt = bool(prompt_text)
            else:
                prompt_text = clean_user_prompt(payload, None)
                should_run_prompt = bool(prompt_text)

        termination = ""
        if should_run_prompt:
            prompt_payload = dict(payload, cwd=cwd, session_id=cid, prompt=prompt_text)
            if gate_root:
                reply = run_json_hook(
                    [sys.executable, os.path.join(HERE, "gate_run.py"), "--host", "antigravity", "prompt"],
                    prompt_payload,
                    timeout=10,
                )
                if reply.get("decision") == "block" and reply.get("reason"):
                    steps.append(make_system_step(system_text="", user_md=format_user_md(reply["reason"])))
                    save_state(state_file, state)
                    return {"injectSteps": steps, "terminationBehavior": "terminate"}
                sys_msg, add_ctx = reply_texts(reply)
                if sys_msg or add_ctx:
                    steps.append(make_system_step(
                        system_text=add_ctx or sys_msg,
                        user_md=format_user_md(sys_msg) if sys_msg else None,
                    ))
            if resume_root:
                reply = run_json_hook(
                    [sys.executable, os.path.join(HERE, "resume_run.py"), "--hook", "prompt"],
                    prompt_payload,
                    timeout=8,
                )
                sys_msg, add_ctx = reply_texts(reply)
                if sys_msg or add_ctx:
                    steps.append(make_system_step(system_text=add_ctx or sys_msg, user_md=sys_msg or None))
            if tracker_root:
                reply = run_json_hook(
                    [sys.executable, os.path.join(HERE, "task_track.py"), "prompt"],
                    prompt_payload,
                    timeout=8,
                )
                sys_msg, add_ctx = reply_texts(reply)
                if sys_msg or add_ctx:
                    steps.append(make_system_step(system_text=add_ctx or sys_msg, user_md=sys_msg or None))

        if has_mycelium:
            my_reply = forward_mycelium_hook("PreInvocation", payload, native_profile, state_file)
            if isinstance(my_reply.get("injectSteps"), list):
                steps.extend(my_reply["injectSteps"])
            if my_reply.get("terminationBehavior"):
                termination = my_reply["terminationBehavior"]

        save_state(state_file, state)
        out = {}
        if steps:
            out["injectSteps"] = steps
        if termination:
            out["terminationBehavior"] = termination
        return out

    if event_name == "PreToolUse":
        norm = gate_run.antigravity_event(dict(payload, cwd=cwd), "tool")
        if gate_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "gate_run.py"), "--host", "antigravity", "tool"],
                dict(payload, cwd=cwd),
                timeout=10,
            )
            hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
            if hook_out.get("permissionDecision") == "deny":
                return {"decision": "deny", "reason": hook_out.get("permissionDecisionReason") or reply.get("systemMessage") or ""}
            sys_msg, add_ctx = reply_texts(reply)
            if sys_msg or add_ctx:
                queue_notice(state, system_text=add_ctx or sys_msg, user_md=sys_msg or None)
        if gate_root and loops_mode(gate_root) != "off":
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "loop_guard.py"), "--host", "antigravity", "tool"],
                norm,
                timeout=8,
            )
            hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
            if hook_out.get("permissionDecision") == "deny":
                return {"decision": "deny", "reason": hook_out.get("permissionDecisionReason") or ""}
            sys_msg, add_ctx = reply_texts(reply)
            if sys_msg or add_ctx:
                queue_notice(state, system_text=add_ctx or sys_msg, user_md=sys_msg or None)
        if tracker_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "task_track.py"), "pre"],
                norm,
                timeout=8,
            )
            hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
            if hook_out.get("permissionDecision") == "deny":
                return {"decision": "deny", "reason": hook_out.get("permissionDecisionReason") or ""}
        if has_mycelium:
            my_reply = forward_mycelium_hook("PreToolUse", payload, native_profile, state_file)
            if my_reply.get("decision") == "deny":
                return {"decision": "deny", "reason": my_reply.get("reason") or ""}
        save_state(state_file, state)
        return {"decision": "allow"}

    if event_name == "PostToolUse":
        enriched = dict(payload, cwd=cwd)
        resolve_post_command_evidence(enriched, records, native_profile, store_parts)
        norm = gate_run.antigravity_event(dict(enriched), "post")
        if gate_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "gate_run.py"), "--host", "antigravity", "post"],
                enriched,
                timeout=17,
            )
            sys_msg, add_ctx = reply_texts(reply)
            if sys_msg or add_ctx:
                queue_notice(state, system_text=add_ctx or sys_msg, user_md=sys_msg or None)
        if resume_root:
            run_json_hook(
                [sys.executable, os.path.join(HERE, "resume_run.py"), "--hook", "post"],
                norm,
                timeout=8,
            )
        if tracker_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "task_track.py"), "post"],
                norm,
                timeout=8,
            )
            sys_msg, add_ctx = reply_texts(reply)
            if sys_msg or add_ctx:
                queue_notice(state, system_text=add_ctx or sys_msg, user_md=None)
        if has_mycelium:
            forward_mycelium_hook("PostToolUse", payload, native_profile, state_file)
        save_state(state_file, state)
        return {}

    if event_name == "PostInvocation":
        init_steps = payload.get("initialNumSteps", 0)
        turn_responses = [
            r for r in records
            if r.get("type") == "PLANNER_RESPONSE" and (r.get("step_index") or 0) >= init_steps
        ]
        planner_step = None
        planner_text = ""
        turn_ending = False
        if turn_responses:
            last_resp = turn_responses[-1]
            if not last_resp.get("tool_calls"):
                turn_ending = True
                planner_step = last_resp.get("step_index")
                planner_text = last_resp.get("content") or ""
        elif isinstance(payload.get("last_assistant_message"), str):
            turn_ending = True
            planner_text = payload["last_assistant_message"]

        if not turn_ending:
            return {}

        steps = drain_notices(state)
        if gate_root and (planner_step is None or state.get("last_stop_step") != planner_step):
            stop_payload = dict(
                payload,
                cwd=cwd,
                session_id=cid,
                last_assistant_message=planner_text,
                stop_hook_active=bool(payload.get("continuationActive")),
            )
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "gate_run.py"), "--host", "antigravity", "stop"],
                stop_payload,
                timeout=27,
            )
            if planner_step is not None:
                state["last_stop_step"] = planner_step
            if reply.get("decision") == "block":
                state["pending_stop_block"] = reply.get("reason") or ""
            sys_msg, _ = reply_texts(reply)
            if sys_msg:
                steps.append(make_system_step(system_text="", user_md=format_user_md(sys_msg)))
        save_state(state_file, state)
        return {"injectSteps": steps} if steps else {}

    if event_name == "Stop":
        stop_active = bool(payload.get("continuationActive") or payload.get("stop_hook_active"))
        last_user_step = state.get("last_user_step")
        planner_step = None
        planner_text = payload.get("last_assistant_message")
        if not isinstance(planner_text, str):
            candidates = [
                r for r in records
                if r.get("type") == "PLANNER_RESPONSE"
                and (last_user_step is None or (r.get("step_index") or 0) >= last_user_step)
            ]
            no_tools = [r for r in candidates if not r.get("tool_calls")]
            chosen = no_tools[-1] if no_tools else (candidates[-1] if candidates else None)
            if chosen is not None:
                planner_step = chosen.get("step_index")
                planner_text = chosen.get("content") or ""
            else:
                planner_text = ""

        block_reasons = []
        if gate_root:
            if planner_step is not None and state.get("last_stop_step") == planner_step:
                pending_block = state.pop("pending_stop_block", None)
                if pending_block and not stop_active:
                    block_reasons.append(pending_block)
            else:
                stop_payload = dict(
                    payload,
                    cwd=cwd,
                    session_id=cid,
                    last_assistant_message=planner_text,
                    stop_hook_active=stop_active,
                )
                reply = run_json_hook(
                    [sys.executable, os.path.join(HERE, "gate_run.py"), "--host", "antigravity", "stop"],
                    stop_payload,
                    timeout=27,
                )
                if planner_step is not None:
                    state["last_stop_step"] = planner_step
                if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                    block_reasons.append(reply["reason"])
                sys_msg, _ = reply_texts(reply)
                if sys_msg:
                    queue_notice(state, system_text="", user_md=format_user_md(sys_msg))

        if gate_root and loops_mode(gate_root) != "off":
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "loop_guard.py"), "--host", "antigravity", "stop"],
                {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active},
                timeout=10,
            )
            if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                block_reasons.append(reply["reason"])
            elif reply.get("systemMessage"):
                queue_notice(state, system_text=reply["systemMessage"], user_md=reply["systemMessage"])

        if resume_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "resume_run.py"), "--hook", "stop"],
                {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active},
                timeout=8,
            )
            if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                block_reasons.append(reply["reason"])
            elif reply.get("systemMessage"):
                queue_notice(state, system_text=reply["systemMessage"], user_md=reply["systemMessage"])

        if tracker_root:
            reply = run_json_hook(
                [sys.executable, os.path.join(HERE, "task_track.py"), "stop"],
                {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active},
                timeout=15,
            )
            if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                block_reasons.append(reply["reason"])

        if has_mycelium:
            my_reply = forward_mycelium_hook("Stop", payload, native_profile, state_file)
            if my_reply.get("decision") == "continue" and my_reply.get("reason"):
                block_reasons.append(my_reply["reason"])

        save_state(state_file, state)
        if block_reasons:
            return {"decision": "continue", "reason": "\n\n".join(r for r in block_reasons if r)}
        if tracker_root and payload.get("fullyIdle", True):
            run_json_hook(
                [sys.executable, os.path.join(HERE, "task_track.py"), "end"],
                {"cwd": cwd, "session_id": cid},
                timeout=8,
            )
        return {}

    return {}


def main(argv):
    event_name = argv[-1] if argv else ""
    if event_name not in LIMITS:
        print("{}")
        return 0
    raw_text = sys.stdin.buffer.read().decode("utf-8", "replace")
    EVENT_CACHE["text"] = raw_text
    try:
        payload = json.loads(raw_text) if raw_text.strip() else {}
    except ValueError:
        payload = None

    if sys.version_info < (3, 12):
        gate_root = find_gate_root(payload if isinstance(payload, dict) else None)
        if gate_root is None:
            print(json.dumps({"decision": "allow"} if event_name == "PreToolUse" else {}))
            return 0
        if not os.environ.get("MYCELIUM_EXTRA_REEXEC"):
            child = subprocess.run(
                ["/bin/sh", os.path.join(HERE, "py.sh"), "--hook", os.path.abspath(__file__)] + list(argv),
                input=raw_text.encode("utf-8"),
                stdout=subprocess.PIPE,
                env=dict(os.environ, MYCELIUM_EXTRA_REEXEC="1"),
            )
            if child.returncode == 0 and child.stdout.strip():
                sys.stdout.write(child.stdout.decode("utf-8", "replace"))
                return 0
        err = RuntimeError(
            "mycelium-extra needs Python 3.12 or later, but the hook ran {} {}; install python3.12 "
            "or later, or set MYCELIUM_EXTRA_PYTHON".format(sys.executable, sys.version.split()[0])
        )
        print(json.dumps(on_error_reply(event_name, err, payload, gate_root)))
        return 0

    try:
        arm_watchdog(event_name)
        if not isinstance(payload, dict):
            raise ValueError("Antigravity hook payload must be a JSON object")
        reply = dispatch_event(event_name, payload)
        signal.alarm(0)
        print(json.dumps(reply if isinstance(reply, dict) else {}))
    except (Exception, Overrun) as err:
        try:
            signal.alarm(0)
        except Exception:
            pass
        print(json.dumps(on_error_reply(event_name, err, payload if isinstance(payload, dict) else None)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
