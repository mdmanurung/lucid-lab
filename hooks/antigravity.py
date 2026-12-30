"""Unified Antigravity lifecycle hook adapter (CLI `agy`, App, and IDE).

Translates Antigravity's protojson hook events (`SessionStart`, `PreInvocation`,
`PreToolUse`, `PostToolUse`, `PostInvocation`, `Stop`) into Lucid Lab's
approval gate, loop guard, handoff-resume, and task tracker, and forwards
`.living/` repositories to Mycelium's `antigravity_hooks.py`.

Usage: antigravity.py SessionStart|PreInvocation|PreToolUse|PostToolUse|PostInvocation|Stop
"""

import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import gate_run  # noqa: E402
import stateio  # noqa: E402
import watchdog  # noqa: E402
STATE_DIR = ".lucid-lab"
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

safe_cwd = gate_run.safe_cwd
Overrun = watchdog.Overrun
remaining_seconds = watchdog.remaining_seconds


def limit_seconds(event_name):
    return watchdog.limit(event_name, limits=LIMITS, default=15)


def arm_watchdog(event_name):
    return watchdog.arm_watchdog(event_name, limits=LIMITS)


def make_system_step(system_text="", user_md=None):
    inner = {"systemMessage": system_text}
    if isinstance(user_md, str) and user_md:
        inner["metadata"] = {"user_markdown": user_md}
    return {"systemMessage": inner}


def format_user_md(text):
    if not isinstance(text, str) or not text:
        return None
    card_markers = ("lucid-lab \u00b7", "\u25b6 approve", "where:", "freeze ", "---|---")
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
    out = translate_error_reply(event_name, raw)
    message = (raw or {}).get("systemMessage")
    if message and event_name in ("PreToolUse", "PostToolUse", "Stop") and out.get("decision") != "deny":
        try:  # these replies cannot carry text, so the next PreInvocation shows it
            data = payload if isinstance(payload, dict) else {}
            path = adapter_state_path(data, gate_root, None, None, data.get("conversationId") or "")
            state = load_state(path)
            queue_notice(state, message, message)
            save_state(path, state)
        except Exception:
            pass
    return out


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
    import resume_run
    if resume_run.is_request(args.get("CommandLine")):
        return os.path.abspath(cwd or ".")
    return None


def find_living_roots(payload, cwd, deadline=None):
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
                timeout=watchdog.remaining(deadline, 5.0),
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


def _legacy_safe_id(cid):
    """Pre-unification truncated stem, used read-only when no canonical `.ag-*` state file exists yet."""
    return re.sub(r"[^\w-]", "_", str(cid or "default"))[:80]


def safe_id(cid):
    return stateio.safe_session(cid, default="default")


def adapter_state_path(payload, gate_root, tracker_root, resume_root, cid, for_write=False):
    art_dir = payload.get("artifactDirectoryPath")
    if isinstance(art_dir, str) and art_dir:
        return os.path.join(art_dir, "scratch", ".ll_antigravity.json")
    root = gate_root or resume_root
    if root or (tracker_root and os.path.isdir(os.path.join(tracker_root, STATE_DIR))):
        base = root or tracker_root
        canonical = os.path.join(base, STATE_DIR, "pending", ".ag-{}.json".format(safe_id(cid)))
        if not for_write and not os.path.isfile(canonical):
            legacy = os.path.join(base, STATE_DIR, "pending", ".ag-{}.json".format(_legacy_safe_id(cid)))
            if legacy != canonical and os.path.isfile(legacy):
                return legacy
        return canonical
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
    target = path
    parts = os.path.normpath(path).split(os.sep)
    if STATE_DIR not in parts:
        folder = os.path.dirname(path)
        os.makedirs(folder, exist_ok=True)
        target = os.path.join(os.path.realpath(folder), os.path.basename(path))
    try:
        with stateio.locked(target + ".lock"):
            stateio.write(target, state)
    except (OSError, ValueError):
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
        scripts_dir = os.path.join(REPO, "skills", "core", "scripts")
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


def forward_timeout(left):
    """Seconds for the forwarded Stop: what the alarm has left, less 2 to answer; 20 when no alarm is set."""
    return max(1, left - 2) if left else 20


def _forward_timeout(deadline=None, cap=20):
    if deadline is not None:
        return watchdog.remaining(deadline, cap, reserve=1.0, floor=1.0)
    return forward_timeout(remaining_seconds())


def forward_mycelium_hook(event_name, payload, native_profile, state_path, timeout=20):
    script = os.path.join(REPO, "skills", "core", "scripts", "antigravity_hooks.py")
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


def reply_texts(reply):
    if not isinstance(reply, dict) or not reply:
        return "", ""
    sys_msg = reply.get("systemMessage") or ""
    hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
    add_ctx = hook_out.get("additionalContext") or ""
    return sys_msg, add_ctx


def dispatch_event(event_name, payload, deadline=None):
    cwd = primary_cwd(payload)
    cid = payload.get("conversationId") or ""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import companions
    import gate
    import gate_run
    import goal_bridge
    import guardrails
    import loop_guard
    import mode as mode_mod
    import resume_run
    import runtime
    import task_track

    root_probe = dict(payload, cwd=cwd)
    try:
        root_probe = runtime.normalize_event(root_probe, host="antigravity", action=EVENT_TO_GATE.get(event_name))
    except runtime.Unreadable:
        pass
    effective_cwd = root_probe.get("cwd") or cwd
    gate_root = gate_run.event_root(root_probe)
    ungated = bool(gate_root and mode_mod.is_ungated(gate_root, cid, effective_cwd))
    resume_root = find_resume_root(cwd, payload)
    tracker_root = runtime.find_tracker_root(cwd)
    living_roots = find_living_roots(payload, cwd, deadline=deadline)
    if not ungated and living_roots:
        ungated = any(mode_mod.is_ungated(lr, cid, effective_cwd) for lr in living_roots)
    native_profile, store_parts = detect_native_profile(payload)
    has_mycelium = bool(living_roots and native_profile)

    # A repository with only the pre-rename gate.json: say the gate is off, or deny when that file asks.
    action = {"PreInvocation": "prompt", "PreToolUse": "tool"}.get(event_name)
    legacy = None
    if action and gate_root is None:
        legacy = gate_run.legacy_reply(action, dict(payload, cwd=cwd, host="antigravity"))
    decision = (legacy or {}).get("hookSpecificOutput") or {}
    if decision.get("permissionDecision") == "deny":
        return {"decision": "deny", "reason": decision.get("permissionDecisionReason")}

    if not any((gate_root, resume_root, tracker_root, has_mycelium, legacy)):
        return {"decision": "allow"} if event_name == "PreToolUse" else {}

    read_state_file = adapter_state_path(payload, gate_root, tracker_root, resume_root, cid, for_write=False)
    state_file = adapter_state_path(payload, gate_root, tracker_root, resume_root, cid, for_write=True)
    state = load_state(read_state_file)
    records = read_transcript_records(payload.get("transcriptPath"))
    if legacy:
        note = legacy["systemMessage"]
        queue_notice(state, system_text=note, user_md=note)

    if event_name == "SessionStart":
        steps = []
        reply = runtime.run_lifecycle(
            "start",
            {"cwd": cwd, "session_id": cid, "workspacePaths": payload.get("workspacePaths") or []},
            host="antigravity",
            deadline=deadline,
        )
        sys_msg, add_ctx = reply_texts(reply)
        if add_ctx or sys_msg:
            steps.append(make_system_step(system_text=add_ctx or sys_msg, user_md=sys_msg or None))
        if gate_root and not ungated:
            summary = goal_bridge.session_summary(gate_root, cid)
            if summary:
                steps.append(make_system_step(system_text=summary, user_md=summary))
        return {"injectSteps": steps} if steps else {}

    if event_name == "PreInvocation":
        steps = drain_notices(state)
        explicit_inputs = [
            r for r in records if r.get("source") == "USER_EXPLICIT" and r.get("type") == "USER_INPUT"
        ]
        inv_num = payload.get("invocationNum", 0)
        prompt_text = ""
        should_run_prompt = False
        has_new_user_step = False
        if inv_num == 0:
            if records:
                if explicit_inputs:
                    user_step = explicit_inputs[-1].get("step_index")
                    if user_step is not None and state.get("last_user_step") != user_step:
                        state["last_user_step"] = user_step
                        state["last_stop_step"] = None
                        state["last_stop_text_hash"] = None
                        state["pending_stop_block"] = None
                        prompt_text = clean_user_prompt(payload, explicit_inputs[-1])
                        should_run_prompt = bool(prompt_text)
                        has_new_user_step = True
            else:
                prompt_text = clean_user_prompt(payload, None)
                should_run_prompt = bool(prompt_text)
                has_new_user_step = bool(prompt_text)

        if gate_root and has_new_user_step and not ungated:
            goal_bridge.reset_turn_counter(gate_root, cid)
        if gate_root and not ungated and not (should_run_prompt and mode_mod.MODE_CMD.match(prompt_text)):
            lock_msg = goal_bridge.pre_invocation_lock_message(
                gate_root, cid, has_new_user_step, user_step=state.get("last_user_step")
            )
            if lock_msg:
                steps.append(make_system_step(system_text="", user_md=lock_msg))
                save_state(state_file, state)
                return {"injectSteps": steps, "terminationBehavior": "terminate"}

        termination = ""
        if should_run_prompt:
            prompt_payload = dict(payload, cwd=cwd, session_id=cid, prompt=prompt_text)
            reply = runtime.run_lifecycle("prompt", prompt_payload, host="antigravity", deadline=deadline) or {}
            ungated = bool(gate_root and mode_mod.is_ungated(gate_root, cid, effective_cwd))
            if not ungated and living_roots:
                ungated = any(mode_mod.is_ungated(lr, cid, effective_cwd) for lr in living_roots)
            if gate_root and not ungated:
                goal_bridge.on_pre_invocation_after_prompt(gate_root, cid, prompt_text, user_step=state.get("last_user_step"))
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

        if has_mycelium and not ungated:
            my_reply = forward_mycelium_hook(
                "PreInvocation", payload, native_profile, state_file, timeout=_forward_timeout(deadline)
            )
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
        enriched = dict(payload, cwd=cwd)
        after_tool = []
        reply = runtime.run_lifecycle("tool", enriched, host="antigravity", after=after_tool, deadline=deadline) or {}
        hook_out = reply.get("hookSpecificOutput") if isinstance(reply.get("hookSpecificOutput"), dict) else {}
        if hook_out.get("permissionDecision") == "deny":
            return {"decision": "deny", "reason": hook_out.get("permissionDecisionReason") or reply.get("systemMessage") or ""}
        sys_msg, add_ctx = reply_texts(reply)
        merged = {"decision": "allow"}
        if hook_out.get("permissionDecision") in ("ask", "force_ask"):
            merged = guardrails.merge_decisions(
                merged,
                {
                    "decision": hook_out["permissionDecision"],
                    "reason": hook_out.get("permissionDecisionReason") or "",
                },
            )
        if gate_root:
            guard_reply = guardrails.handle_event("tool", enriched, gate_root, state=state)
            merged = guardrails.merge_decisions(merged, guard_reply)
            if merged.get("decision") == "deny":
                save_state(state_file, state)
                return merged
        if has_mycelium and not ungated:
            my_reply = forward_mycelium_hook(
                "PreToolUse", payload, native_profile, state_file, timeout=_forward_timeout(deadline)
            )
            if my_reply.get("decision") in ("deny", "force_ask", "ask"):
                merged = guardrails.merge_decisions(merged, my_reply)
        if merged.get("decision") != "deny":
            if sys_msg or add_ctx:
                queue_notice(state, system_text=add_ctx or sys_msg, user_md=sys_msg or None)
            for fn in after_tool:
                try:
                    fn()
                except Exception:
                    pass
        save_state(state_file, state)
        return merged

    if event_name == "PostToolUse":
        enriched = dict(payload, cwd=cwd)
        resolve_post_command_evidence(enriched, records, native_profile, store_parts)
        reply = runtime.run_lifecycle("post", enriched, host="antigravity", deadline=deadline) or {}
        sys_msg, add_ctx = reply_texts(reply)
        if sys_msg or add_ctx:
            queue_notice(state, system_text=add_ctx or sys_msg, user_md=sys_msg if gate_root else None)
        if gate_root:
            if not ungated:
                goal_bridge.bind_pending_owner(gate_root, cid, enriched)
            guardrails.handle_event("post", enriched, gate_root, records=records)
        if has_mycelium and not ungated:
            forward_mycelium_hook(
                "PostToolUse", payload, native_profile, state_file, timeout=_forward_timeout(deadline)
            )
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
            stop_payload = runtime.normalize_event(
                dict(
                    payload,
                    cwd=cwd,
                    session_id=cid,
                    last_assistant_message=planner_text,
                    stop_hook_active=bool(payload.get("continuationActive")),
                ),
                host="antigravity",
                action="stop",
            )
            reply = gate.handle_event("stop", stop_payload, gate_root, deadline=deadline) or {}
            if planner_step is not None:
                state["last_stop_step"] = planner_step
            if planner_text:
                state["last_stop_text_hash"] = hashlib.sha256(planner_text.encode("utf-8")).hexdigest()[:16]
            if reply.get("decision") == "block":
                state["pending_stop_block"] = reply.get("reason") or ""
            sys_msg, _ = reply_texts(reply)
            if sys_msg:
                steps.append(make_system_step(system_text="", user_md=format_user_md(sys_msg)))
            card_note = None if ungated else companions.plan_card_notice(
                planner_text, gate_root, host="antigravity", deadline=deadline
            )
            if card_note:
                steps.append(make_system_step(system_text="", user_md=format_user_md(card_note)))
        hg_kind, hg_line = goal_bridge.detect_human_gate(planner_text) if (gate_root and not ungated) else (None, None)
        if hg_kind:
            goal_bridge.pause_at_gate(
                gate_root,
                cid,
                hg_kind,
                label=hg_line,
                user_step=state.get("last_user_step"),
                planner_step=planner_step,
            )
            state.pop("pending_stop_block", None)
            if not steps:
                pause_md = format_user_md("lucid-lab goal bridge: paused at human gate ({}).".format(hg_kind))
                steps.append(make_system_step(system_text="", user_md=pause_md))
            save_state(state_file, state)
            return {"injectSteps": steps, "terminationBehavior": "terminate"}
        save_state(state_file, state)
        return {"injectSteps": steps} if steps else {}

    if event_name == "Stop":
        if payload.get("fullyIdle") is False:
            return {}
        term_reason = payload.get("terminationReason")
        abnormal_stop = bool(payload.get("error")) or (
            isinstance(term_reason, str)
            and bool(term_reason)
            and term_reason not in ("NO_TOOL_CALL", "model_stop")
        )
        if abnormal_stop:
            if has_mycelium and not ungated:
                left = signal.alarm(0) if hasattr(signal, "SIGALRM") else 0
                timeout = watchdog.remaining(deadline, 20, reserve=1.0, floor=1.0) if deadline is not None else forward_timeout(left)
                forward_mycelium_hook("Stop", payload, native_profile, state_file, timeout)
            return {}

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
        hg_kind, hg_line = goal_bridge.detect_human_gate(planner_text) if (gate_root and not ungated) else (None, None)
        if hg_kind:
            planner_hash = hashlib.sha256(planner_text.encode("utf-8")).hexdigest()[:16] if planner_text else None
            already_checked = (
                (planner_step is not None and state.get("last_stop_step") == planner_step)
                or (planner_step is None and planner_hash is not None and state.get("last_stop_text_hash") == planner_hash)
            )
            if not already_checked:
                stop_payload = runtime.normalize_event(
                    dict(
                        payload,
                        cwd=cwd,
                        session_id=cid,
                        last_assistant_message=planner_text,
                        stop_hook_active=stop_active,
                    ),
                    host="antigravity",
                    action="stop",
                )
                reply = gate.handle_event("stop", stop_payload, gate_root, deadline=deadline) or {}
                if planner_step is not None:
                    state["last_stop_step"] = planner_step
                if planner_hash is not None:
                    state["last_stop_text_hash"] = planner_hash
                sys_msg, _ = reply_texts(reply)
                if sys_msg:
                    queue_notice(state, system_text="", user_md=format_user_md(sys_msg))
            goal_bridge.pause_at_gate(
                gate_root,
                cid,
                hg_kind,
                label=hg_line,
                user_step=state.get("last_user_step"),
                planner_step=planner_step,
            )
            queue_notice(
                state,
                system_text="",
                user_md=format_user_md("lucid-lab goal bridge: paused at human gate ({}).".format(hg_kind)),
            )
            save_state(state_file, state)
            return {}

        goal_rec = goal_bridge.load_goal(gate_root, cid) if (gate_root and not ungated) else None
        goal_state = goal_rec.get("state") if isinstance(goal_rec, dict) else None
        goal_active = goal_state in ("active", "finishing_handoff")
        goal_paused = goal_state in ("paused_at_gate", "awaiting_approval")

        if gate_root:
            planner_hash = hashlib.sha256(planner_text.encode("utf-8")).hexdigest()[:16] if planner_text else None
            already_checked = (
                (planner_step is not None and state.get("last_stop_step") == planner_step)
                or (planner_step is None and planner_hash is not None and state.get("last_stop_text_hash") == planner_hash)
            )
            if already_checked:
                pending_block = state.pop("pending_stop_block", None)
                state["last_stop_text_hash"] = None
                if pending_block and not stop_active:
                    block_reasons.append(pending_block)
            else:
                stop_payload = runtime.normalize_event(
                    dict(
                        payload,
                        cwd=cwd,
                        session_id=cid,
                        last_assistant_message=planner_text,
                        stop_hook_active=stop_active,
                    ),
                    host="antigravity",
                    action="stop",
                )
                reply = gate.handle_event("stop", stop_payload, gate_root, deadline=deadline) or {}
                if planner_step is not None:
                    state["last_stop_step"] = planner_step
                if planner_hash is not None:
                    state["last_stop_text_hash"] = planner_hash
                if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                    block_reasons.append(reply["reason"])
                sys_msg, _ = reply_texts(reply)
                if sys_msg:
                    queue_notice(state, system_text="", user_md=format_user_md(sys_msg))

        overran = False
        comp_block_reasons = []
        try:  # a gate block above survives an overrun in any later check
            if gate_root:
                if not watchdog.expired(deadline, reserve=1.0):
                    after_loop = []
                    reply = loop_guard.handle_event(
                        "stop",
                        {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active},
                        gate_root,
                        after=after_loop,
                        deadline=deadline,
                    ) or {}
                    if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                        block_reasons.append(reply["reason"])
                    elif reply.get("systemMessage"):
                        queue_notice(state, system_text=reply["systemMessage"], user_md=reply["systemMessage"])
                    for fn in after_loop:
                        try:
                            fn()
                        except Exception:
                            pass

                if not watchdog.expired(deadline, reserve=1.0):
                    after_comp = []
                    comp_payload = {
                        "cwd": cwd,
                        "session_id": cid,
                        "last_assistant_message": planner_text,
                        "stop_hook_active": stop_active,
                        "host": "antigravity",
                    }
                    comp_reply = companions.handle_event(
                        "stop", comp_payload, gate_root, after=after_comp, deadline=deadline
                    ) or {}
                    if comp_reply.get("decision") == "block" and comp_reply.get("reason"):
                        comp_block_reasons.append(comp_reply["reason"])
                        if not stop_active:
                            block_reasons.append(comp_reply["reason"])
                    elif comp_reply.get("systemMessage") and not gate.PLAN_STATUS.search(planner_text or ""):
                        queue_notice(state, system_text=comp_reply["systemMessage"], user_md=comp_reply["systemMessage"])
                    for fn in after_comp:
                        try:
                            fn()
                        except Exception:
                            pass

                if goal_active and not watchdog.expired(deadline, reserve=1.0):
                    goal_reason = goal_bridge.handle_stop(
                        gate_root,
                        cid,
                        planner_text,
                        companion_block_reasons=comp_block_reasons,
                        deadline=deadline,
                    )
                    if goal_reason:
                        block_reasons.append(goal_reason)

            if resume_root:
                reply = resume_run.handle_event("stop", {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active}) or {}
                if reply.get("decision") == "block" and not stop_active and reply.get("reason"):
                    block_reasons.append(reply["reason"])
                elif reply.get("systemMessage"):
                    queue_notice(state, system_text=reply["systemMessage"], user_md=reply["systemMessage"])

            if tracker_root and not watchdog.expired(deadline, reserve=1.0):
                suppress_tracker = bool(
                    gate_root and (
                        mode_mod.is_native_explore(gate_root, cid, cwd)
                        or (not ungated and goal_bridge.suppress_task_track_stop(gate_root, cid))
                    )
                )
                reply = task_track.handle_event(
                    "stop",
                    {"cwd": cwd, "session_id": cid, "stop_hook_active": stop_active},
                    tracker_root,
                    deadline=deadline,
                ) or {}
                if reply.get("decision") == "block" and not stop_active and not suppress_tracker and reply.get("reason"):
                    block_reasons.append(reply["reason"])
                elif reply.get("systemMessage") and not suppress_tracker:
                    queue_notice(state, system_text=reply["systemMessage"], user_md=reply["systemMessage"])

            if has_mycelium and not goal_paused and not ungated and not watchdog.expired(deadline, reserve=1.0):
                left = signal.alarm(0) if hasattr(signal, "SIGALRM") else 0  # the subprocess timeout bounds it now
                timeout = watchdog.remaining(deadline, 20, reserve=1.0, floor=1.0) if deadline is not None else forward_timeout(left)
                my_reply = forward_mycelium_hook("Stop", payload, native_profile, state_file, timeout)
                if my_reply.get("decision") == "continue" and my_reply.get("reason"):
                    block_reasons.append(my_reply["reason"])
        except Overrun as error:
            if not block_reasons:  # nothing to keep: main applies on_error and journals it
                raise
            overran = True
            note = "{}; later Stop checks did not finish".format(error)
            if gate_root:
                import gate_run
                gate_run.error_output("stop", note, cwd, dict(payload, session_id=cid), "antigravity", gate_root)
            note = "lucid-lab: {}.".format(note)
            queue_notice(state, system_text=note, user_md=note)

        save_state(state_file, state)
        if block_reasons:
            return {"decision": "continue", "reason": "\n\n".join(r for r in block_reasons if r)}
        if tracker_root and not overran and payload.get("fullyIdle", True) and not watchdog.expired(deadline, reserve=1.0):
            task_track.handle_event("end", {"cwd": cwd, "session_id": cid}, tracker_root, deadline=deadline)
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
        ran, output = gate_run.reexec_python312(os.path.abspath(__file__), list(argv), raw_text, require_output=True)
        if ran:
            sys.stdout.write(output)
            return 0
        err = gate_run.python_version_error()
        print(json.dumps(on_error_reply(event_name, err, payload, gate_root)))
        return 0

    try:
        deadline = arm_watchdog(event_name)
        if not isinstance(payload, dict):
            raise ValueError("Antigravity hook payload must be a JSON object")
        reply = dispatch_event(event_name, payload, deadline=deadline)
        watchdog.disarm_watchdog()
        print(json.dumps(reply if isinstance(reply, dict) else {}))
    except (Exception, Overrun) as err:
        watchdog.disarm_watchdog()
        print(json.dumps(on_error_reply(event_name, err, payload if isinstance(payload, dict) else None)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
