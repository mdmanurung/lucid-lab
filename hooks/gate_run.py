"""Hook entry point: load the gate only in a repository that turned it on.

Most repositories never run init, yet every prompt, tool call, and turn end runs this hook,
and loading gate.py is most of its cost. This reads the event, looks for
.lucid-lab/gate.json the way gate.find_root does, and imports the gate only when the
file is there, or when the event cannot be read, so gate.py reports it as it always has.
"""

import json
import math
import os
import re
import sys
import tempfile
import time


def safe_cwd():
    """os.getcwd(), or "/" when the process folder was deleted (it would raise on every call)."""
    try:
        return os.getcwd()
    except OSError:
        return "/"

sys.dont_write_bytecode = True  # leave no __pycache__ in the plugin folder
STATE_DIR = ".lucid-lab"
LEGACY_DIR = ".mycelium-extra"  # the pre-rename state folder: never read, only reported
EVENT = {}
HOOK_EVENT = {"prompt": "UserPromptSubmit", "tool": "PreToolUse", "post": "PostToolUse", "stop": "Stop"}


class Unreadable(Exception):
    """The event cannot be decoded, so the gate did not run; error_output decides what that means."""


def find_root(cwd, state=STATE_DIR):  # gate.find_root, copied so the gate need not load; a test checks they agree
    path = os.path.abspath(cwd or ".")
    while True:
        if os.path.isfile(os.path.join(path, state, "gate.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


PATCH_TARGET = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.M)


def targets(event):
    """The paths a tool call names, so its gate root can be found when the event cwd has none."""
    data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    found = []
    for source in (data, args):
        for key in ("file_path", "filePath", "path", "notebook_path", "Path", "TargetFile", "AbsolutePath", "Cwd"):
            value = source.get(key)
            if isinstance(value, str) and value:
                found.append(value)
        for key in ("command", "patchText", "patch", "Patch"):
            patch_text = source.get(key)
            if isinstance(patch_text, str) and "*** " in patch_text:
                for target in PATCH_TARGET.findall(patch_text):
                    cleaned = target.strip()
                    if cleaned:
                        found.append(cleaned)
    command = data.get("command") or data.get("cmd") or args.get("CommandLine") or ""
    if isinstance(command, list):
        command = " ".join(str(word) for word in command)
    if isinstance(command, str):
        for word in command.replace("'", " ").replace('"', " ").split():
            if "/" in word and not word.startswith("-"):
                found.append(word)
    return found


def cd_folders(event, cwd):
    """Every tracked folder a `cd` / `pushd` in a Bash command moves to, in order.

    Walks all segments (stripping leading keywords/wrappers like `then`, `time`, `command`)
    without stopping on non-`cd` segments, so `true && cd proj && snakemake` from the folder
    above the repository still finds which repository the call runs in.
    """
    data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    command = data.get("command") or data.get("cmd") or args.get("CommandLine") or ""
    if isinstance(command, list):
        command = " ".join(str(word) for word in command)
    if not isinstance(command, str) or not ("cd" in command or "pushd" in command):
        return []
    base = (args.get("Cwd") if isinstance(args.get("Cwd"), str) and args.get("Cwd") else None) or cwd
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        from shellwords import CD_LEAD, UnknownFolder, cd_target, command_words, scoped_segments
        folder = base
        stack = []
        found = []
        for tokens, opened, closed, _heredocs, _before in scoped_segments(command):
            for _ in range(closed):
                if stack:
                    folder = stack.pop()
            for _ in range(opened):
                stack.append(folder)
            words = command_words(tokens)
            while words and words[0] in CD_LEAD:
                words = words[1:]
            if not words or words[0] not in ("cd", "pushd"):
                continue
            moved = cd_target(folder, words)
            folder = moved
            if moved and not isinstance(moved, UnknownFolder):
                path = str(moved)
                if path not in found:
                    found.append(path)
        return found
    except Exception:  # an unreadable command, or an interpreter too old for shellwords: no move is followed
        return []


def leading_cd_folder(event, cwd):
    """Compatibility alias returning the last tracked `cd` / `pushd` folder, or None."""
    folders = cd_folders(event, cwd)
    return folders[-1] if folders else None


def event_root(event, state=STATE_DIR):
    """The gate root for this event: the event cwd's, else the root of a path the call names.

    An agent whose shell sits outside the repository but runs `/repo/analysis/a.R` is still
    checked: the gate loads from the repository the run aims at, and relative paths keep
    resolving against the event's own cwd.
    """
    cwd = event.get("cwd") or safe_cwd()
    root = find_root(cwd, state)
    if root is not None:
        return root
    for moved in cd_folders(event, cwd):
        root = find_root(moved, state)
        if root is not None:
            return root
    for target in targets(event):
        target = os.path.expanduser(target)
        path = target if os.path.isabs(target) else os.path.join(cwd, target)
        root = find_root(path if os.path.isdir(path) else os.path.dirname(path), state)
        if root is not None:
            return root
    for workspace in event.get("workspacePaths") if isinstance(event.get("workspacePaths"), list) else []:
        if isinstance(workspace, str) and workspace:
            root = find_root(workspace, state)
            if root is not None:
                return root
    return None


def legacy_reply(action, event):
    """For a repository that holds only `.mycelium-extra/gate.json`, the prompt or tool reply that says the gate is
    off; None anywhere else. A tool call is denied when that old file asks for it (on_error deny, or preset strict
    with no on_error)."""
    if action not in ("prompt", "tool") or event_root(event) is not None:
        return None
    root = event_root(event, LEGACY_DIR)
    if root is None:
        return None
    launcher = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ll")
    note = ("lucid-lab: {} has {}/gate.json and no {}/gate.json, so the approval gate is OFF here. Migrate with "
            "`{} migrate --repo {}`.".format(root, LEGACY_DIR, STATE_DIR, launcher, root))
    try:
        with open(os.path.join(root, LEGACY_DIR, "gate.json"), encoding="utf-8") as handle:
            config = json.load(handle)
        deny = config.get("on_error", "deny" if config.get("preset") == "strict" else "allow") == "deny"
    except Exception:  # unreadable: it cannot opt in, as in error_output
        deny = False
    name = HOOK_EVENT[action]
    if action == "tool":
        import gate
        import runtime
        call = runtime.normalize_event(event, host=event.get("host"), action=action)
        if gate.writes_legacy_state(call, root):  # whatever on_error says: migrate would trust a forged file
            reason = note + (" This call is blocked because it writes into {}/, which `migrate` turns into gate "
                             "state. Do not work around this block.".format(LEGACY_DIR))
            return {"systemMessage": note, "hookSpecificOutput": {
                "hookEventName": name, "permissionDecision": "deny", "permissionDecisionReason": reason}}
    if deny and action == "tool":
        return {"systemMessage": note, "hookSpecificOutput": {
            "hookEventName": name, "permissionDecision": "deny", "permissionDecisionReason":
            note + " This call is blocked because that file sets on_error to deny. Do not work around this block; "
            "ask the user to run the migration in their own terminal."}}
    reply = {"systemMessage": note}
    if action == "prompt":
        reply["hookSpecificOutput"] = {"hookEventName": name, "additionalContext": note}
    return reply


def with_notice(reply, notice):
    """`reply` with the legacy notice in front of its own messages."""
    if not notice:
        return reply
    merged = dict(reply or {})
    merged["systemMessage"] = "\n\n".join(m for m in (notice["systemMessage"], merged.get("systemMessage")) if m)
    output = notice.get("hookSpecificOutput") or {}
    if output.get("additionalContext"):
        own = merged.get("hookSpecificOutput") or {}
        merged["hookSpecificOutput"] = dict(own, hookEventName=output["hookEventName"], additionalContext="\n\n".join(
            m for m in (output["additionalContext"], own.get("additionalContext")) if m))
    return merged


def identity(event, host=None):
    """Who and which call an error belongs to, as far as the event can be decoded; None for what it cannot."""
    event = event if isinstance(event, dict) else {}
    call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
    found = {"host": host or event.get("host"),
             "session_id": event.get("session_id") or event.get("thread_id") or event.get("conversationId"),
             "call_id": event.get("tool_use_id") or event.get("tool_call_id") or event.get("call_id") or call.get("id")}
    return dict((key, value if isinstance(value, (str, int)) and not isinstance(value, bool) else None)
                for key, value in found.items())


SEEN = "gate-errors.seen.json"
SEEN_CAP = 40  # stamps kept across all sessions
REPEAT_SECONDS = 3600  # a broken gate is said again after this long, so a fix that broke again is not silent


def already_reported(root, session, name, error, outcome=""):
    """True when this session already saw this error for this event, with the same outcome (allow or deny, and
    the note), within the last hour: a broken gate says so once per event kind, not on every tool call. This
    dedupes the shown message only; the journal line is always written. Remembers a few sessions at once in
    `gate-errors.seen.json` ({"sessions": {session: {key: stamp}}}, at most SEEN_CAP stamps, oldest evicted
    first) and writes it through a temp file and os.replace. Best effort; with no session id or no state
    folder nothing is ever a repeat."""
    if not root or not isinstance(session, str) or not session:
        return False
    folder = os.path.join(root, STATE_DIR)
    path, now = os.path.join(folder, SEEN), time.time()
    key = "{}\t{}\t{}".format(name, error, outcome)
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle).get("sessions", {})
        sessions = dict((sid, dict((k, v) for k, v in keys.items() if isinstance(v, (int, float))))
                        for sid, keys in loaded.items() if isinstance(keys, dict))
    except Exception:
        sessions = {}
    stamp = sessions.get(session, {}).get(key)
    if isinstance(stamp, (int, float)) and 0 <= now - stamp < REPEAT_SECONDS:
        return True
    sessions.setdefault(session, {})[key] = now
    entries = sorted(((v, sid, k) for sid, keys in sessions.items() for k, v in keys.items()), reverse=True)
    sessions = {}
    for stamp, sid, k in entries[:SEEN_CAP]:  # the newest stamps survive, whoever wrote them
        sessions.setdefault(sid, {})[k] = stamp
    temp = None
    try:
        handle, temp = tempfile.mkstemp(prefix=SEEN + ".", dir=folder)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump({"sessions": sessions}, out)
        os.replace(temp, path)
    except Exception:
        if temp:
            try:
                os.remove(temp)
            except OSError:
                pass
    return False


def error_output(name, error, cwd, event=None, host=None, root=None):
    """The hook's reply when the gate itself broke. It fails open unless gate.json sets
    "on_error": "deny", which blocks every tool call the gate could not check. It reads gate.json on
    its own, so it works when gate.py cannot even be imported; an unreadable file cannot opt in. The error is
    logged with the event, decision, host, session and call id when the event could be decoded."""
    note, policy = "", "allow"
    try:
        root = root or find_root(cwd)  # the root the event named, when gate.main found one the cwd does not
        with open(os.path.join(root, STATE_DIR, "gate.json"), encoding="utf-8") as config:
            loaded = json.load(config)
            if not isinstance(loaded, dict):
                raise TypeError("gate.json must be a JSON object")
            value = loaded.get("on_error", "deny" if loaded.get("preset") == "strict" else "allow")
        if value in ("allow", "deny"):
            policy = value
        else:
            note = ' "on_error" in gate.json must be "allow" or "deny"; allowing.'
    except Exception as problem:
        what = "must be a JSON object" if isinstance(problem, TypeError) else "is unreadable"
        note = " gate.json {}, so it cannot say what to do on an error; allowing.".format(what) if root else ""
    repeat = already_reported(root, identity(event, host).get("session_id"), name, error,
                               "{}|{}|{}".format(policy, note, host or ""))
    try:  # best-effort record, always written: verify counts the journal, so a repeat must leave a line
        line = json.dumps(dict(identity(event, host), ts=int(time.time()), schema_version=1, event=name, error=str(error),
                               decision="deny" if policy == "deny" and name == "tool" else "allow")) + "\n"
        with open(os.path.join(root, STATE_DIR, "gate-errors.jsonl"), "a", encoding="utf-8") as log:
            log.write(line)
    except Exception:
        if root:
            note += " The error could not be recorded in gate-errors.jsonl."
    message = "lucid-lab gate error ({}): {}; the gate did not run.".format(name, error)
    if repeat and not (policy == "deny" and name == "tool"):
        return {}  # told once this session; a repeat is journaled but its message is not shown again
    if name == "post":  # the tool call already ran; only its receipt is missing
        message = message.replace("the gate did not run.", "the tool call ran, but no receipt was recorded for it.")
    if policy == "deny" and name == "tool":
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": message.replace("the gate did not run.",
                "blocked because gate.json sets on_error to deny. Do not work around this block; "
                "the user can fix the gate or set on_error to allow.") + note}}
    return {"systemMessage": message + note}


def opencode_exit_code(response):
    """The exit code from an OpenCode shell tool result, or None.

    The shell tool reports the outcome `completed` even for a nonzero exit and puts the code
    in `metadata.exit`, mirrored in `output.exit`; the gate reads `exit_code`/`exitCode` keys.
    A boolean is not a code. Anything else (a background task, a tool error) is a gap.
    """
    if not isinstance(response, dict):
        return None
    for holder in (response, response.get("metadata"), response.get("output")):
        if isinstance(holder, dict):
            code = holder.get("exit")
            if isinstance(code, int) and not isinstance(code, bool):
                return code
    return None


def opencode_event(event):
    """Normalize one OpenCode V2 plugin payload into the gate's hook vocabulary.

    The plugin sends OpenCode's own tool names (`shell`, `edit`, `write`, `patch`) and inputs;
    the gate handles Bash, Edit, Write and apply_patch. A failed post event becomes
    PostToolUseFailure with the error's message and metadata, so no exit status is read from a
    path it does not describe; a shell result's `metadata.exit` becomes `exit_code`. Like the
    rest of this file, it stays parseable by Python 3.6.
    """
    data = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if event.get("tool_input") is not None and not isinstance(event.get("tool_input"), dict):
        raise Unreadable("the OpenCode tool_input is not an object, so the tool call cannot be read")
    name = event.get("tool_name", "")
    if name == "shell":
        event["tool_name"] = "Bash"
        command = data.get("command", data.get("cmd", ""))
        if isinstance(command, list):  # a list argv, quoted like the Codex path
            import shlex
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
        code = opencode_exit_code(event.get("tool_response"))
        if code is not None:
            response = event.get("tool_response")
            event["tool_response"] = dict(response, exit_code=code)
    event.pop("status", None)
    return event


def antigravity_prompt_text(raw):
    """Extract the user's typed text from lastUserInput or a <USER_REQUEST> transcript wrapper."""
    if not isinstance(raw, str):
        return ""
    import re
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.DOTALL)
    return match.group(1).strip() if match else raw.strip()


def antigravity_event(event, action):
    """Normalize one Antigravity CLI/App/IDE hook payload into the gate's hook vocabulary."""
    event.setdefault("session_id", event.get("conversationId"))
    transcript = event.get("transcriptPath")
    if isinstance(transcript, str) and transcript and not event.get("transcript_path"):
        full = os.path.join(os.path.dirname(transcript), "transcript_full.jsonl")
        event["transcript_path"] = full if os.path.isfile(full) else transcript
    if action == "prompt" and "prompt" not in event:
        event["prompt"] = antigravity_prompt_text(event.get("lastUserInput") or "")
    if event.get("continuationActive") is True:
        event.setdefault("stop_hook_active", True)
    event.setdefault("hook_event_name", HOOK_EVENT.get(action))
    call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else None
    if call is not None or event.get("tool_name"):
        call = call or {}
        if call.get("args") is not None and not isinstance(call.get("args"), dict):
            raise Unreadable("the Antigravity toolCall.args is not an object, so the tool call cannot be read")
        raw_name = call.get("name") or event.get("tool_name") or ""
        args = call.get("args") if isinstance(call.get("args"), dict) else (
            event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {})
        step_idx = event.get("stepIdx")
        call_id = call.get("id") or event.get("tool_use_id") or (
            "ag-step-{}".format(step_idx) if isinstance(step_idx, int) and not isinstance(step_idx, bool) else None)
        if call_id:
            event["tool_use_id"] = call_id
        if raw_name == "run_command":
            event["tool_name"] = "Bash"
            command = args.get("CommandLine", args.get("command", ""))
            if isinstance(args.get("Cwd"), str) and args["Cwd"]:
                event["cwd"] = args["Cwd"]
            ti = dict(args, command=command if isinstance(command, str) else "")
            if (args.get("IsDaemon") is True or args.get("Blocking") is False
                    or args.get("run_in_background") is True
                    or (isinstance(event.get("tool_input"), dict) and event["tool_input"].get("run_in_background") is True)):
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
            event["tool_input"] = dict(args, command=args.get("command", args.get("patchText", args.get("patch", ""))))
        elif raw_name in ("read_file", "view_file"):
            target = args.get("Path", args.get("AbsolutePath", args.get("TargetFile", args.get("file_path", ""))))
            event["tool_name"] = "Read"
            event["tool_input"] = dict(args, file_path=target if isinstance(target, str) else "")
    if action == "post" and isinstance(event.get("error"), str) and event["error"].strip():
        event["hook_event_name"] = "PostToolUseFailure"
    return event


def run(argv):
    host = None
    original = list(argv)
    all_hooks = os.environ.get("LL_ALL_HOOKS") == "1"
    clean_argv = [argv[0]]
    i = 1
    while i < len(argv):
        if argv[i] == "--all":
            all_hooks = True
            i += 1
        elif argv[i] == "--host" and i + 1 < len(argv) and argv[i + 1] in ("codex", "opencode", "antigravity"):
            host = EVENT["host"] = argv[i + 1]
            i += 2
        else:
            clean_argv.append(argv[i])
            i += 1
    argv = clean_argv
    text = sys.stdin.buffer.read().decode("utf-8", "replace")  # Claude Code sends UTF-8, whatever the locale
    EVENT["text"] = text
    try:
        event = json.loads(text)
        if host:
            event["host"] = host
            text = json.dumps(event)
    except Exception:
        pass  # an unreadable event: gate.py fails open and says so
    # Everything up to here stays parseable by Python 3.6, so an old interpreter is reported, not a SyntaxError.
    if sys.version_info < (3, 12):
        try:
            decoded = json.loads(text)
        except Exception:
            decoded = None
        if find_root((decoded.get("cwd") if isinstance(decoded, dict) else None) or safe_cwd()) is None and not (
                isinstance(decoded, dict) and event_root(decoded)):
            return 0
        # A hooks.json registered before 0.9.76 runs python3 directly, and a directory marketplace keeps that
        # registration until the plugin is updated: hand the event to py.sh once instead of failing open.
        ran, output = reexec_python312(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_run.py"),
                                       original[1:], EVENT["text"])
        if ran:  # its reply stands, including its own report if py.sh found nothing newer
            sys.stdout.write(output)
            return 0
        raise python_version_error()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import runtime
    # Host payload decoding belongs at the launcher boundary.
    action = argv[1] if len(argv) == 2 else None
    try:
        decoded = json.loads(text)
    except ValueError:
        decoded = None  # an unreadable event: gate.py fails open and says so
    legacy = legacy_reply(action, decoded) if isinstance(decoded, dict) else None
    if legacy and (legacy.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny":
        print(json.dumps(legacy))
        return 0
    # Errors from here reach main(), which applies on_error.
    if isinstance(decoded, dict):
        if all_hooks and action in ("prompt", "tool", "post", "stop", "start", "end"):
            after = []
            reply = with_notice(runtime.run_lifecycle(action, decoded, host=host, after=after), legacy)
            if reply:
                print(json.dumps(reply))
                sys.stdout.flush()
            disarm_watchdog()  # the reply is out: an Overrun now would print a second one
            for record in after:  # only once the reply is out: a killed hook loses nothing
                try:
                    record()
                except Exception:
                    pass
            return 0
        text = json.dumps(runtime.normalize_event(decoded, host=host, action=action))
    root = None
    try:
        decoded = json.loads(text)
        if isinstance(decoded, dict):
            root = event_root(decoded)
            if len(argv) == 2 and root is None:
                if legacy:
                    print(json.dumps(legacy))
                return 0
    except (ValueError, TypeError):
        pass
    if len(argv) == 2 and argv[1] not in ("prompt", "tool", "post", "stop"):
        return 0
    import gate
    return gate.main(argv, text, root)


LIMITS = {"prompt": 8, "tool": 8, "post": 17, "stop": 27, "start": 8, "end": 8}  # seconds: under hooks.json's limits
WATCHDOG_DEADLINE = None


def limit(event_name, limits=None, default=15):
    """Watchdog seconds for this hook. The test runner sets LUCID_LAB_TEST_HOOK_SCALE (a number of at
    least 1) so a loaded test machine does not trip the limit; a real host session never sets it."""
    table = LIMITS if limits is None else limits
    try:
        scale = max(1.0, float(os.environ.get("LUCID_LAB_TEST_HOOK_SCALE", "1")))
    except ValueError:
        scale = 1.0
    base = table[event_name] if limits is None else table.get(event_name, default)
    return int(math.ceil(base * scale))


class Overrun(BaseException):  # not Exception: gate.py's best-effort handlers must not swallow it
    """The hook used its time; main reports it through error_output so the host sees a reply, not a timeout."""


def arm_watchdog(event_name, limits=None):
    """Raise Overrun in the main thread shortly before the host would kill the hook. A hook that the host
    kills reads as a failed hook on every call; this one answers (fails open unless on_error is deny)."""
    global WATCHDOG_DEADLINE
    import signal
    table = LIMITS if limits is None else limits
    if not hasattr(signal, "SIGALRM") or event_name not in table:
        WATCHDOG_DEADLINE = None
        return

    seconds = limit(event_name, limits=table)
    WATCHDOG_DEADLINE = time.monotonic() + seconds

    def expire(signum, frame):
        raise Overrun("the {} hook ran past {} s and was stopped".format(event_name, seconds))
    signal.signal(signal.SIGALRM, expire)
    signal.alarm(seconds)


def disarm_watchdog():
    """Cancel any active SIGALRM watchdog and clear its deadline."""
    global WATCHDOG_DEADLINE
    WATCHDOG_DEADLINE = None
    try:
        import signal
        if hasattr(signal, "SIGALRM"):
            return signal.alarm(0)
    except Exception:
        pass
    return 0


def remaining_seconds():
    """Whole seconds remaining before the armed watchdog expires, or 0 if unarmed."""
    if WATCHDOG_DEADLINE is None:
        return 0
    return max(1, int(math.ceil(WATCHDOG_DEADLINE - time.monotonic())))


def reexec_python312(script_path, argv, raw_text, require_output=False):
    """Re-exec `script_path` once via `py.sh --hook` when invoked under Python < 3.12.

    Returns (True, stdout_text) if the re-exec succeeded, else (False, None).
    """
    if os.environ.get("LUCID_LAB_REEXEC"):
        return False, None
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    child = subprocess.run(
        ["/bin/sh", os.path.join(here, "py.sh"), "--hook", script_path] + list(argv),
        input=raw_text.encode("utf-8"),
        stdout=subprocess.PIPE,
        env=dict(os.environ, LUCID_LAB_REEXEC="1"),
    )
    if child.returncode == 0 and (not require_output or child.stdout.strip()):
        return True, child.stdout.decode("utf-8", "replace")
    return False, None


def python_version_error():
    """Standard error raised when the hook is running on Python < 3.12 after re-exec fallback."""
    return RuntimeError(
        "lucid-lab needs Python 3.12 or later, but the hook ran {} {}; install python3.12 "
        "or later, or set LUCID_LAB_PYTHON".format(sys.executable, sys.version.split()[0])
    )


def main(argv):
    try:
        arm_watchdog(argv[-1])
        return run(argv)
    except (Exception, Overrun) as error:  # the gate would not load: still honour on_error
        try:
            event = json.loads(EVENT.get("text", ""))
            cwd = event.get("cwd")
        except Exception:
            event, cwd = None, None
        disarm_watchdog()
        try:  # the repository the call names, which the event's cwd may lie outside
            root = event_root(event)
        except Exception:
            root = None
        print(json.dumps(error_output(argv[-1], error, cwd or safe_cwd(), event, EVENT.get("host"), root)))
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
