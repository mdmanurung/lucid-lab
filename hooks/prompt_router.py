"""Typed user-prompt command routing, consent recording, and prompt hints for the plan-approval gate.

Handles `approve`, `approve resume`, `card`, `freeze`, `allow/stop explore`, `gate on/off`,
`hints on/off`, `send packet`, `confirm write`, `/goal` pause, `focus`, and `where` commands.
`hooks/gate.py` imports and re-exports every public symbol here so external callers and
`mock.patch.object(gate, ...)` keep working. Stdlib-only.
"""

import json
import os
import re
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from cards import clean, freeze_entry, freeze_moved
from pinning import changed_pins, hash_budget
from plantable import plan_grants
from shell_writes import PATCH_TARGET
from shellwords import Word, command_words, repo_relative, scoped_segments

APPROVE = re.compile(r"^\s*approve(?:\s+(?:plan|amendment|freeze))?(?:\s+([0-9a-f]{8}))?(?:\s+(\d{1,4}))?\s*[.!]?\s*$", re.IGNORECASE)
APPROVE_RESUME = re.compile(r"^\s*approve\s+resume\s+([0-9a-f]{8})\s*[.!]?\s*$", re.IGNORECASE)
EXPLORE_GRANT = re.compile(r"^\s*(?:(allow|stop)\s+explore|explore\s+(on|off))(?:\s+([0-9a-f]{8}))?\s*[.!]?\s*$", re.IGNORECASE)
SEND_PACKET = re.compile(r"send packet ([0-9a-f]{12,64})")  # no looser than review_packet.py's consent check
CONFIRM_WRITE = re.compile(r"confirm write ([0-9a-f]{8})")
WRITE_CONSENT_HOURS = 1
# the script, or `ll verify` / `cli.py verify`, the documented launcher form
VERIFY_WRITE = re.compile(r"""scripts/verify\.py|(?:^|[\s/"'])(?:ll|cli\.py)["']?\s+verify(?![\w-])""")
HINTS_TOGGLE = re.compile(r"^\s*hints (on|off)\s*[.!]?\s*$", re.IGNORECASE)
GATE_TOGGLE = re.compile(r"^\s*gate (on|off)\s*[.!]?\s*$", re.IGNORECASE)
GOAL = re.compile(r"^\s*/goal(?:\s+(.*\S))?\s*$", re.DOTALL)  # Claude Code's built-in /goal
GOAL_CLEAR = {"clear", "stop", "off", "reset", "none", "cancel"}
GOAL_TAIL_BYTES = 2 * 1024 * 1024
CARD_ASK = re.compile(r"^\s*card ([0-9a-f]{8})(?:\s+(checks|diff|full))?\s*[.!]?\s*$", re.IGNORECASE)
FREEZE = re.compile(r"^\s*freeze ([0-9a-f]{8})\s*[.!]?\s*$", re.IGNORECASE)
NEAR_COMMAND = re.compile(r"^\s*(approve|allow\s+explore|stop\s+explore|explore|send\s+packet|hints|gate|card)\b",
                          re.IGNORECASE)  # a prompt that starts like a command but did not parse as one
# (pattern, command, condition); first match wins. "living": only where .living/ exists;
# "unplanned": only with no active approval. Specific rules go before the broad analysis one.
PROMPT_HINTS = [(re.compile(pattern, re.IGNORECASE), command, condition) for pattern, command, condition in (
    (r"\b(wrap up|hand ?off|new session|fresh session|continue later)\b", "/lucid-lab:handoff", None),
    (r"\bnew analysis\b|\bscaffold", "/lucid-lab:new-analysis", None),
    (r"\bwhich decisions?\b|\bconflicting decisions?\b|\bdecisions? (still )?binds?\b",
     "/lucid-lab:decision-status", None),
    (r"\bsample (table|sheet)\b|\bcohort counts?\b", "/lucid-lab:data-contract-check", None),
    (r"\b(brainstorm|ideas|what are we missing)\b", "/lucid-lab:ideas", None),
    (r"\bingest\b|\bregister (the |a )?data(set)?\b|\bnew data\b", "/lucid-lab:core ingest", "living"),
    (r"\b(write[- ]?up|report)\b", "/lucid-lab:report", None),
    (r"\b(review|audit|sanity[- ]check)\b", "/lucid-lab:review", "living"),
    (r"\b(analy[sz]e|analysis|differential|pseudobulk|clustering|regression|enrichment|re-?run)\b",
     "/lucid-lab:grill", "unplanned"),
)]
# A request that names Mycelium or its command gets no hint; a path or a name such as `mycelium-extra` does not.
NAMES_MYCELIUM = re.compile(r"[/$]mycelium:|(?<![./\w-])mycelium(?![\w/-])", re.IGNORECASE)
SCRIPTS_PINNED_FROM = 1791289996  # 2026-10-06 12:33 UTC: 0.9.44 first wrote `scripts` to a pending entry

_gate = None


def _bind(gate_module):
    global _gate
    if _gate is None or gate_module.__name__ == "gate":
        _gate = gate_module


def _gate_mod():
    mod = sys.modules.get("gate") or _gate
    if mod is not None:
        return mod
    import gate as mod
    return mod


def _g(name, default=None):
    mod = sys.modules.get("gate") or _gate
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    if default is not None:
        return default
    import gate as mod
    return getattr(mod, name)


def grant_path(root, session_id):
    return _g("state_path")(root, "explore-grants", _g("safe_session")(session_id) + ".json")


def explore_granted(root, session_id):
    return os.path.isfile(grant_path(root, session_id))


def log_explore(root, event, segment, paths, extra=None):
    _g("append_line")(_g("state_path")(root, "explore.log"), dict(
        extra or {}, ts=time.time(), session_id=event.get("session_id"), command=segment, paths=paths))


def explore_scope_of(root, session_id):
    """The scope of this session's grant (`allow explore <hash>`), or None for a plain session grant."""
    scope = (_g("read_json")(grant_path(root, session_id), {}) or {}).get("scope")
    return scope if isinstance(scope, dict) and scope.get("hash") else None


def make_explore_scope(root, config, session_id, digest):
    """(scope, None) from an active approval of this session, else (None, why not). The scope keeps that approval's
    instance, the analysis paths and commands its plan grants, and its declared protected files and steps."""
    approvals = _g("active_approvals")(root, config, session_id or "")
    if approvals is None:
        return None, _g("scan_timeout_message")(root)
    record = next((r for r in approvals if r["hash"] == digest), None)
    if record is None:
        return None, ("lucid-lab: no active approved plan {} in this session (active: {}), so no scoped "
                      "exploration was allowed. Approve it first (`approve plan {}`), or type `allow explore` "
                      "alone for the broader session-wide development grant.".format(
                          digest, ", ".join(r["hash"] for r in approvals) or "none", digest))
    paths, commands = plan_grants(root, record.get("plan", ""), config)
    scope = {"hash": digest, "instance_id": record.get("instance_id"), "analysis_paths": paths,
             "commands": commands}
    scope.update((key, record[key]) for key in ("validation", "execution") if record.get(key))
    return scope, None


def goal_ended(event, since=0):
    """True when the transcript's last /goal check, written after byte `since` (where the transcript ended when
    this /goal was set), says met or failed (Claude Code 2.1.316 writes a `goal_status` attachment at each
    check: `met`, or `failed` when judged impossible)."""
    # ponytail: reads the last 2 MB only; a status further back counts as still running. Each check writes one,
    # so the newest is near the end at the next prompt or Stop.
    try:
        with open(event.get("transcript_path"), "rb") as handle:
            handle.seek(0, 2)
            handle.seek(max(since, handle.tell() - GOAL_TAIL_BYTES))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return False
    for line in reversed(lines):
        if '"goal_status"' not in line:
            continue
        try:
            status = json.loads(line).get("attachment") or {}
        except (ValueError, AttributeError):
            continue
        if isinstance(status, dict) and status.get("type") == "goal_status":
            return bool(status.get("met") or status.get("failed"))
    return False


def goal_pause(argv, event, root, *, write_json_fn=None):
    """(skip, notice). `/goal <condition>` pauses the gate for this session; `/goal clear`, or the goal met or
    failed, ends the pause. While paused every hook is silent, as with `gate off`."""
    if event.get("host") == "antigravity":
        return False, None
    path = _g("state_path")(root, "goal", _g("safe_session")(event.get("session_id")) + ".json")
    match = GOAL.match(event.get("prompt") or "") if argv[1] == "prompt" else None
    if match and match.group(1) and match.group(1).lower() not in GOAL_CLEAR:
        if not event.get("transcript_path"):  # Codex and OpenCode send none, so nothing would say the goal ended
            return False, None
        try:
            offset = os.path.getsize(event["transcript_path"])
        except (OSError, TypeError):
            offset = 0
        (write_json_fn or _g("write_json"))(
            path, {"set_at": time.time(), "condition": match.group(1)[:200], "transcript_offset": offset})
        return True, ("lucid-lab: gate paused for this goal. Runs need no approved plan and no receipts are "
                      "written until the goal is met or fails, or `/goal clear`.")
    if not os.path.isfile(path):
        return False, None
    if match and match.group(1):
        os.remove(path)
        return True, "lucid-lab: goal cleared, so the gate's pause ends."
    record = _g("read_json")(path, None)
    if isinstance(record, dict) and record.get("mode") == "gated":
        return False, None
    since = record.get("transcript_offset") if isinstance(record, dict) else None
    since = since if isinstance(since, int) else 0  # absent in files from before 0.22.2: count from 0
    if argv[1] in ("prompt", "stop") and goal_ended(event, since):
        os.remove(path)
        return False, "lucid-lab: the goal ended, so the gate applies again."
    return True, None


def hints_on(root):
    return os.path.isfile(_g("state_path")(root, "hints.json"))


def prompt_hint(prompt, root, config):
    if not hints_on(root) or prompt.lstrip().startswith(("/", "$")) or NAMES_MYCELIUM.search(prompt):
        return None
    active_approvals = _g("active_approvals")
    for pattern, command, condition in PROMPT_HINTS:
        if not pattern.search(prompt):
            continue
        if condition == "living" and not os.path.isdir(os.path.join(root, ".living")):
            continue
        if condition == "unplanned" and active_approvals(root, config) != []:
            continue
        return {"systemMessage": "lucid-lab hint: this fits {}".format(command),
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": (
                    "lucid-lab hint: this request fits `{}`. Name it to the user in one line and ask "
                    "before switching to it; do not invoke it unasked.".format(command))}}
    return None


def plan_ready(entry):
    """Whether a pending plan was fully prepared. Entries from 0.9.44 to 0.9.70 have no `ready` field, but
    wrote `scripts` only after pinning finished (the first save held hash, ts, text and pins), so an entry
    without `ready` counts as ready only with `scripts`. Before 0.9.44 nothing marked completion: those
    entries (older than that release) stay approvable."""
    if "ready" in entry:
        return bool(entry["ready"])
    return "scripts" in entry or entry.get("ts", 0) < SCRIPTS_PINNED_FROM


def packet_consent(event, root, prefix, *, write_json_fn=None):
    """Record the user's consent to send one prepared review packet (`review-consent/<digest>.json`), the only
    place consent is written. The prefix must name exactly one prepared packet folder that has its manifest."""
    state_path = _g("state_path")
    folder = state_path(root, "review-packets")
    digests = [name for name in (os.listdir(folder) if os.path.isdir(folder) else [])
               if re.fullmatch(r"[0-9a-f]{64}", name) and name.startswith(prefix)
               and os.path.isfile(os.path.join(folder, name, "manifest.json"))]
    if not digests:
        return ("lucid-lab: no consent recorded: no prepared review packet matches `{}`. Prepare it with "
                "`review_packet.py prepare` and type the exact line `review_packet.py preview` prints.".format(prefix))
    if len(digests) > 1:
        return ("lucid-lab: no consent recorded: {} prepared packets match `{}`, so nothing was recorded; "
                "type a longer prefix.".format(len(digests), prefix))
    digest = digests[0]
    (write_json_fn or _g("write_json"))(
        state_path(root, "review-consent", digest + ".json"),
        {"schema": "lucid-lab.review-consent.v1", "digest": digest,
         "session_id": event.get("session_id") or "unknown", "ts": time.time(), "prompt": event.get("prompt")})
    return ("lucid-lab: consent recorded for review packet {}. Next: run `review_packet.py verify --digest {}` "
            "immediately before sending, and send exactly the files it lists.".format(digest, digest[:12]))


def pending_writes(root, consented):
    """Unexpired write-pending records (`hooks/confirm_write.py prepare`) whose consent is (not) recorded."""
    state_path = _g("state_path")
    read_json = _g("read_json")
    folder = state_path(root, "write-pending")
    found = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        record = read_json(os.path.join(folder, name), {})
        if not isinstance(record, dict) or time.time() - record.get("ts", 0) > WRITE_CONSENT_HOURS * 3600:
            continue
        given = os.path.isfile(state_path(root, "write-consent", str(record.get("id")) + ".json"))
        if given == consented:
            found.append(record)
    return found


def write_consent(event, root, ident, *, write_json_fn=None):
    """Record the user's consent to one pending write (`write-consent/<id>.json`), the only place it is written."""
    state_path = _g("state_path")
    record = _g("read_json")(state_path(root, "write-pending", ident + ".json"), None)
    if not isinstance(record, dict) or time.time() - record.get("ts", 0) > WRITE_CONSENT_HOURS * 3600:
        return ("lucid-lab: no consent recorded: no unexpired pending write `{}`. The skill prepares it with "
                "`confirm_write.py prepare` and prints the exact line to type.".format(ident))
    (write_json_fn or _g("write_json"))(
        state_path(root, "write-consent", ident + ".json"),
        {"schema": "lucid-lab.write-consent.v1", "id": ident, "kind": record.get("kind"),
         "session_id": event.get("session_id") or "unknown", "ts": time.time(), "prompt": event.get("prompt")})
    return ("lucid-lab: consent recorded for the {} write to {}. It is valid for {} hour; the agent may "
            "write now.".format(record.get("kind"), ", ".join(record.get("targets") or []), WRITE_CONSENT_HOURS))


READ_ONLY_CONFIRM = frozenset({"cat", "ls", "head", "tail", "stat"})
_CONFIRM_REDIRECT = re.compile(r"^(?:\d*[<>]|&>)")


def _is_readonly_confirm_command(command):
    """True iff every shell segment is a pure read-only cat/ls/head/tail/stat with no redirections or substitutions."""
    if not isinstance(command, str) or not command.strip():
        return False
    segs = list(scoped_segments(command))
    if not segs:
        return False
    for tokens, _opened, _closed, heredocs, _before in segs:
        if heredocs:
            return False
        if any(getattr(tok, "subs", None) for tok in tokens):
            return False
        if any(not isinstance(tok, Word) and _CONFIRM_REDIRECT.match(tok) for tok in tokens):
            return False
        words = command_words(tokens)
        if not words:
            return False
        if os.path.basename(words[0]) not in READ_ONLY_CONFIRM:
            return False
    return True


def confirm_denial(root, event, config):
    """A deny for a write the user has not confirmed, or None. Only with `confirm_writes` on. A path write is
    stopped when a pending record names its target and no consent exists; `verify.py write` needs a consent of
    kind verify-write. Cooperative: a skill that never prepares a pending write is not stopped, except verify."""
    if config.get("confirm_writes") is not True:
        return None
    deny = _g("deny")
    tool, tool_input = event.get("tool_name", ""), event.get("tool_input") or {}
    cwd = event.get("cwd") or root
    if tool == "apply_patch":
        names = [name.strip() for _, name in PATCH_TARGET.findall(tool_input.get("command", ""))]
    elif tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        names = [tool_input.get("file_path") or tool_input.get("notebook_path") or ""]
    elif tool == "Bash":
        names = []
    else:
        return None
    rels = [repo_relative(root, cwd, name) for name in names if name]
    command = tool_input.get("command", "") if tool == "Bash" else ""
    if tool == "Bash" and _is_readonly_confirm_command(command):
        return None
    if tool == "Bash" and VERIFY_WRITE.search(command) and re.search(r"(?:^|\s)write(?:\s|$)", command):
        if not any(r.get("kind") == "verify-write" for r in pending_writes(root, True)):
            return deny("lucid-lab: confirm_writes is on, so `verify write` needs your confirmation. Run "
                        "`hooks/confirm_write.py prepare --kind verify-write --target <analysis folder>`, "
                        "show the user the line it prints, and wait for them to type it.")
    for record in pending_writes(root, False):
        hit = [t for t in record.get("targets") or []
               if (command and t in command) or any(r and (r == t or r.startswith(t + "/")) for r in rels)]
        if hit:
            return deny("lucid-lab: confirm_writes is on and the {} write to {} is not confirmed. Ask the "
                        "user to type exactly `confirm write {}`, then write.".format(
                            record.get("kind"), ", ".join(hit), record.get("id")))
    return None


def resume_approval(root, config, event, wanted, *, tool_hash_seconds=None, write_json_fn=None, deadline=None):
    """Re-bind an unexpired, unchanged-input approved plan to the current session without re-grilling."""
    state_path = _g("state_path")
    path = state_path(root, "approvals", wanted + ".json")
    record = _g("read_json")(path, None)
    if not isinstance(record, dict) or not isinstance(record.get("plan"), str) or not isinstance(record.get("approved_at"), (int, float)):
        return "lucid-lab: no approved plan {} found to resume. Nothing was approved.".format(wanted)
    horizon = time.time() - float(config["approval_hours"]) * 3600
    if record["approved_at"] < horizon:
        return ("lucid-lab: approved plan {} has expired (older than {} h) and cannot be resumed. "
                "Present the plan again and approve it with `approve`.".format(wanted, config["approval_hours"]))
    session_id = event.get("session_id")
    if not session_id:
        return ("lucid-lab: cannot resume plan {} because this event carried no session id; "
                "a run is matched to its approval by session.".format(wanted))
    seconds = tool_hash_seconds if tool_hash_seconds is not None else _g("TOOL_HASH_SECONDS", 8)
    budget = hash_budget(config, seconds, deadline=deadline)
    pins = record.get("pins") or {}
    changes, skipped = changed_pins(root, pins, budget, {})
    if changes:
        return ("lucid-lab: cannot resume plan {} because pinned inputs changed: {}. "
                "Re-check these inputs, present the plan again, and approve with `approve`.".format(
                    wanted, "; ".join(changes)))
    if record.get("validation"):
        val_changes = _g("blocks_module")().changes(root, record["validation"])
        if val_changes:
            return ("lucid-lab: cannot resume plan {} because pinned validation files changed: {}. "
                    "Present the plan again and approve with `approve`.".format(
                        wanted, "; ".join("check {}: {} {}".format(c, p, s) for c, p, s in val_changes)))
    if record.get("session_id") == session_id:
        return "lucid-lab: plan {} is already active in this session; nothing to do.".format(wanted)
    updated = dict(record)
    updated["resumed_from_session"] = record.get("session_id")
    updated["resumed_at"] = time.time()
    updated["session_id"] = session_id
    updated.setdefault("schema_version", _g("SCHEMA_VERSION", 1))
    if not updated.get("instance_id"):
        updated["instance_id"] = _g("write_instance")(root, updated, True)
    clear_scan_memo = _g("clear_scan_memo")
    clear_scan_memo()
    (write_json_fn or _g("write_json"))(path, updated)
    clear_scan_memo()
    _g("log_approval")(root, event, {
        "hash": wanted, "text": updated["plan"], "pins": pins,
        "scripts": updated.get("scripts") or {}, "kind": "resume",
    }, updated["approved_at"], None)
    remaining_h = max(0.0, (updated["approved_at"] + float(config["approval_hours"]) * 3600 - time.time()) / 3600.0)
    listing = _g("listing")
    skip_note = (" Pinned inputs not re-checked (limit): {}.".format(listing(skipped)) if skipped else "")
    return ("lucid-lab: resumed approved plan {} in this session (~{:.1f} h remaining in original {} h window). "
            "{}{}".format(
                wanted, remaining_h, config["approval_hours"],
                "Pinned inputs unchanged: {}.".format(listing(pins)) if pins else "No inputs pinned.",
                skip_note))


def where_card(event, root, config, prompt):
    """The typed `where`, `where short` or `where all` card (hooks/whereami.py), or None when the prompt is
    anything else. A card that cannot be built comes back as a one-line error block, never as None, so the
    typed word is not passed to the model unexplained. Reads files; grants nothing."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import whereami
        verb = whereami.VERB.match(prompt)
        if not verb:
            return None
        mode = (verb.group(1) or "").lower() or None
    except Exception as error:
        return "where: could not load the card ({}: {}).".format(type(error).__name__, error)
    cwd = event.get("cwd") or os.getcwd()
    try:
        return whereami.answer(root, cwd, mode, event.get("session_id"), config)
    except Exception as error:
        name = None
        try:
            name = whereami.locate(root, cwd, event.get("session_id"))
        except Exception:
            pass
        return "where: could not build the card for {} ({}: {}). Run /lucid-lab:where to see the full error.".format(
            name or "this folder", type(error).__name__, error)


def on_prompt(event, root, config, deadline=None):
    """Typed `mode`, `focus` and `where` commands first; every other prompt goes to the existing handler, and while this session
    has an open focus a bare hint (or nothing) also carries the one advisory focus line."""
    prompt = event.get("prompt") or ""
    mode_mod = _g("mode_module")()
    if mode_mod.MODE_CMD.match(prompt):
        return mode_mod.apply_command(
            root,
            prompt,
            session_id=event.get("session_id"),
            config=config,
            host=event.get("host"),
            deadline=deadline,
        )
    focus_module = _g("focus_module")
    if re.match(r"\s*focus\b", prompt, re.IGNORECASE):
        module = focus_module()
        verb = module.VERB.match(prompt)
        if verb:
            try:
                if verb.group(1).lower() == "status":
                    return {"decision": "block", "reason": module.status(_gate_mod(), root, config, event)}
                if verb.group(1).lower() == "end":
                    command = ("end", None, None)
                else:
                    command = ("switch" if verb.group(2) else "start", verb.group(3), (verb.group(4) or "").lower() or None)
                message = module.change(_gate_mod(), root, config, event, command)
            except module.FocusError as error:
                return {"decision": "block", "reason": str(error)}
            return {"systemMessage": message,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    bare = re.match(r"^\s*focus(?:\s+(?:switch\s+)?(\S+))?\s*[.!]?\s*$", prompt, re.IGNORECASE)
    if bare and not focus_module().VERB.match(prompt):  # `focus demo`, `focus`: say the shape instead of nothing
        module = focus_module()
        word = (bare.group(1) or "").rstrip(".!")
        near = ["{}/{}".format(top, word) for top in module.roots_of(config)
                if word and re.fullmatch(module.PART, word) and os.path.isdir(os.path.join(root, top, word))]
        reason = ("lucid-lab: nothing changed. `focus` needs a folder with a slash, such as `focus analysis/<name>` "
                  "(also `focus status`, `focus end`, `focus switch <folder>`).")
        if near:
            reason += " Did you mean `focus {}`?".format(near[0])
        return {"decision": "block", "reason": reason}
    if re.match(r"\s*where\b", prompt, re.IGNORECASE):
        card = where_card(event, root, config, prompt)
        if card:
            return {"decision": "block", "reason": card}
    result = prompt_commands(event, root, config, deadline=deadline)
    if os.path.isdir(_g("state_path")(root, "focus")) and (
            result is None or str(result.get("systemMessage", "")).startswith("lucid-lab hint")):
        line = focus_module().context_line(root, event.get("session_id"))
        if line:
            extra = ((result or {}).get("hookSpecificOutput") or {}).get("additionalContext")
            result = dict(result or {}, hookSpecificOutput={
                "hookEventName": "UserPromptSubmit", "additionalContext": (extra + "\n" if extra else "") + line})
    return result


def prompt_commands(event, root, config, *, freeze_entry_fn=None, write_json_fn=None, deadline=None):
    state_path = _g("state_path")
    read_json = _g("read_json")
    write_json = write_json_fn or _g("write_json")
    safe_session = _g("safe_session")
    state_lock = _g("state_lock")
    mode_module = _g("mode_module")
    prompt = event.get("prompt") or ""
    confirm = CONFIRM_WRITE.fullmatch(prompt.strip().lower())
    if confirm:
        message = write_consent(event, root, confirm.group(1), write_json_fn=write_json)
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    consent = SEND_PACKET.fullmatch(prompt.strip().lower())
    if consent:
        message = packet_consent(event, root, consent.group(1), write_json_fn=write_json)
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    toggle = HINTS_TOGGLE.match(prompt)
    if toggle:
        path = state_path(root, "hints.json")
        if toggle.group(1).lower() == "on":
            write_json(path, {"on_at": time.time()})
            message = ("lucid-lab: command hints on for this repository. "
                       "`hints off` turns them off.")
        else:
            if os.path.isfile(path):
                os.remove(path)
            message = "lucid-lab: command hints off for this repository."
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    toggle = GATE_TOGGLE.match(prompt)
    if toggle:  # main() lets this through while the gate is off
        path = state_path(root, "off.json")
        if toggle.group(1).lower() == "off":
            write_json(path, {"off_at": time.time()})
            message = ("lucid-lab: gate off for this repository. Runs need no approved plan; no plans are "
                       "pinned and no receipts are written. Approvals already given are kept. `gate on` turns it "
                       "back on.")
        else:
            sid = event.get("session_id")
            goal = state_path(root, "goal", safe_session(sid) + ".json")
            mode_module().set_mode(
                root, "mindful", session_id=sid, repo=True, activated_by="gate on", deadline=deadline
            )
            if os.path.isfile(goal):
                os.remove(goal)
            message = "lucid-lab: gate on for this repository. Gated runs need an approved plan again."
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    grant = EXPLORE_GRANT.match(prompt)
    if grant:
        path = grant_path(root, event.get("session_id"))
        action = (grant.group(1) or grant.group(2)).lower()
        scope_hash = grant.group(3)
        explore_var = _g("EXPLORE_VAR", "LUCID_LAB_EXPLORE")
        if action in ("allow", "on"):
            scope, problem = (None, None) if not scope_hash else make_explore_scope(
                root, config, event.get("session_id"), scope_hash.lower())
            record = {"granted_at": time.time(), "session_id": event.get("session_id")}
            if problem:
                message = problem
            elif scope:
                write_json(path, dict(record, scope=scope))
                message = ("lucid-lab: exploratory runs allowed for this session, scoped to approved plan {} "
                           "(approval instance {}). Prefix a gated run with {}=1; runs on {} need no further "
                           "approval, a run outside them is denied, and a change to the plan's protected test or "
                           "exact-execution files is reported (reportable runs then need re-approval). Scope "
                           "checks are path and declared-file based, advisory beyond that. Each run is logged and "
                           "never counts as validation. `stop explore` ends this.".format(
                               scope["hash"], scope.get("instance_id") or "unknown", explore_var,
                               ", ".join(scope["analysis_paths"]) or "no gated path"))
            else:
                write_json(path, record)
                message = ("lucid-lab: exploratory runs allowed for this session. Prefix a gated run "
                           "with {}=1; each one is logged and listed as not reportable. This is the broader, "
                           "session-wide development grant (any gated path); `allow explore <plan hash>` "
                           "limits it to an approved plan. `stop explore` ends this.".format(explore_var))
        else:
            sid = event.get("session_id")
            if os.path.isfile(path):
                os.remove(path)
            mode_mod = mode_module()
            st = mode_mod.resolve(root, sid, event.get("cwd"))
            if st["mode"] == "explore" and st["source"] in ("session", "parent_session", "repo"):
                return mode_mod.apply_command(
                    root,
                    "mode mindful",
                    session_id=sid,
                    config=config,
                    host=event.get("host"),
                    deadline=deadline,
                )
            message = "lucid-lab: exploratory runs are no longer allowed in this session."
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    freeze = FREEZE.match(prompt)
    if freeze:  # answered here, like `card`: the user reads the card, the agent does not
        fe = freeze_entry_fn or _g("freeze_entry", freeze_entry)
        entry, shown = fe(root, config, freeze.group(1).lower(), deadline=deadline) if deadline is not None else fe(
            root, config, freeze.group(1).lower())
        if entry:
            session = safe_session(event.get("session_id"))
            path = state_path(root, "pending", session + ".json")
            with state_lock(root, "pending-" + session):  # the lock on_stop holds: a parallel stop's plan is kept
                kept = [p for p in read_json(path, []) if isinstance(p, dict) and p.get("hash") != entry["hash"]]
                write_json(path, (kept + [entry])[-10:])
        return {"decision": "block", "reason": shown}
    resume = APPROVE_RESUME.match(prompt)
    if resume:
        message = resume_approval(
            root, config, event, resume.group(1).lower(), write_json_fn=write_json, deadline=deadline
        )
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    match = APPROVE.match(prompt)
    steps, steps_notice = _g("checkpoint_steps")(config)
    if match and match.group(2) and not steps:  # a step number answers a checkpoint question; none is open
        match = None
    session = safe_session(event.get("session_id"))
    pending = [p for p in read_json(state_path(root, "pending", session + ".json"), [])
               if isinstance(p, dict) and isinstance(p.get("hash"), str)]  # a hand-edited file holds no plan
    ask = CARD_ASK.match(prompt)
    if ask:  # answered here, so the agent never sees it
        plan = next((p for p in pending if p["hash"] == ask.group(1).lower()), None)
        part = (ask.group(2) or "full").lower()
        if plan is None:
            shown = "lucid-lab: no pending plan {} in this session.".format(ask.group(1))
        elif plan.get("invalid"):  # it has no approvable card: do not claim it showed one
            shown = ("lucid-lab: plan {} has an invalid validation-bindings or exact-execution block ({}), so "
                     "it has no full card. Nothing was approved.".format(
                         plan["hash"], clean(plan["invalid"][0], 160)))
        else:
            shown = (plan.get("card") or {}).get(part) or "lucid-lab: plan {} showed its full card.".format(
                plan["hash"])
            path = state_path(root, "pending", session + ".json")
            with state_lock(root, "pending-" + session):  # the card just shown is the plan a bare `approve` takes
                now = [p for p in read_json(path, []) if isinstance(p, dict) and isinstance(p.get("hash"), str)]
                write_json(path, [p for p in now if p["hash"] != plan["hash"]] + [p for p in now if p["hash"] == plan["hash"]])
        return {"decision": "block", "reason": shown}
    known = ", ".join(p["hash"] + ("" if plan_ready(p) else " (invalid block)" if p.get("invalid") else " (preparing)")
                      for p in pending) or "none"
    if not match:
        if re.search(r"\bapprove (?:plan|amendment|freeze|resume)\b", prompt, re.IGNORECASE) and len(prompt) < 200:
            message = ("lucid-lab: nothing approved. To approve, send only `approve` "
                       "(or `approve resume <8-hex>` to re-bind an active plan; pending in this session: {}).".format(known))
            return {"systemMessage": message}
        if mode_module().MODE_NEAR.match(prompt) and len(prompt.split()) <= 4:
            message = ("lucid-lab: `{}` did not parse as a mode command, so nothing changed. Use `mode explore`, "
                       "`mode explore <8-hex>`, `mode explore --repo`, `mode explore --unsafe`, `mode mindful`, "
                       "`mode status`, or `mode preview`.".format(clean(prompt.strip(), 40)))
            return {"systemMessage": message,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
        near = NEAR_COMMAND.match(prompt)
        if near and len(prompt.split()) <= 4:  # a near-miss command must not be ignored in silence; longer is prose
            message = ("lucid-lab: `{}` did not parse as a command, so nothing changed. Use `approve` "
                       "(or `approve plan <8-hex>`, `approve amendment <hash>`, `approve freeze <hash>`, "
                       "`approve resume <8-hex>`), `allow explore` "
                       "or `allow explore <8-hex>`, `stop explore`, `send packet <hash>`, `hints on|off`, `gate on|off`, or `card "
                       "<hash> [full|checks|diff]`.".format(clean(prompt.strip(), 40)))
            return {"systemMessage": message,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
        return prompt_hint(prompt, root, config)
    # Without a hash, `approve` takes the card shown last in this session, if it is still waiting.
    def approved_since_shown(p):
        record = read_json(state_path(root, "approvals", p["hash"] + ".json"), {})
        at = record.get("approved_at") if isinstance(record, dict) else None
        return isinstance(at, (int, float)) and not isinstance(at, bool) and at >= (p.get("ts") or 0)
    waiting = [p for p in pending if plan_ready(p) and not p.get("invalid") and not approved_since_shown(p)]
    if match.group(1) is None and pending and pending[-1] not in waiting and plan_ready(pending[-1]) and (
            not pending[-1].get("invalid") and approved_since_shown(pending[-1])):
        message = "lucid-lab: plan {} is already approved; nothing to do.{}".format(
            pending[-1]["hash"], " Other plans still waiting in this session: {}.".format(
                ", ".join(p["hash"] for p in waiting)) if waiting else "")
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    if match.group(1) is None and not (pending and pending[-1] in waiting):
        message = ("lucid-lab: nothing approved. `approve` takes the plan shown last, and it is not waiting "
                   "(pending in this session: {}). Show the plan again, or send `approve plan <hash>`.".format(known))
        return {"systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
    wanted = (match.group(1) or pending[-1]["hash"]).lower()
    plan = next((p for p in pending if p["hash"] == wanted), None)
    said = re.match(r"^\s*approve (plan|amendment|freeze)\b", prompt, re.IGNORECASE)
    verb = said.group(1).lower() if said else None
    kind = "freeze" if plan and plan.get("freeze") else plan.get("kind") if plan else None
    if plan is None:
        message = ("lucid-lab: no pending plan {} in this session (pending: {}). "
                   "Nothing was approved.".format(wanted, known))
    elif verb and kind and verb != kind:  # the verb names a narrower or different consent than the card shows
        message = ("lucid-lab: plan {} is {} {} card, so approve it with `approve {} {}`; nothing was "
                   "approved.".format(wanted, "an" if kind == "amendment" else "a", kind, kind, wanted))
    elif plan.get("invalid"):  # its validation-bindings or exact-execution block did not pass
        message = ("lucid-lab: plan {} has an invalid validation-bindings or exact-execution block ({}). "
                   "Nothing was approved. Fix the block and show the plan again.".format(
                       wanted, clean(plan["invalid"][0], 160)))
    elif plan.get("freeze") and freeze_moved(root, config, plan):  # a script changed after the card was shown
        message = ("lucid-lab: {} changed after the freeze card for plan {} was shown ({}). Nothing was "
                   "approved: send `freeze {}` to review the current code.".format(
                       "a script" if len(freeze_moved(root, config, plan)) == 1 else "scripts", wanted,
                       ", ".join(freeze_moved(root, config, plan)[:3]), wanted))
    elif not plan_ready(plan):  # preparation was interrupted; approving would drop the pins
        message = ("lucid-lab: plan {} was not fully prepared (inputs, scripts or card). Nothing was "
                   "approved. Show the plan again so it is prepared, then approve it.".format(wanted))
    else:
        reply, checkpoint = _g("checkpoint_reply")(root, session, plan, 0 if plan.get("freeze") else steps, match.group(2))
        if reply:
            return {"systemMessage": reply,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": reply}}
        pins = plan.get("pins") or {}
        scripts = plan.get("scripts") or {}
        record = {"hash": wanted, "approved_at": time.time(), "session_id": event.get("session_id"),
                  "plan": plan["text"], "pins": pins, "scripts": scripts, "schema_version": _g("SCHEMA_VERSION", 1)}
        record.update((key, plan[key]) for key in ("validation", "execution") if plan.get(key))
        record["instance_id"] = _g("write_instance")(root, record, bool(plan.get("ready")))
        clear_scan_memo = _g("clear_scan_memo")
        clear_scan_memo()
        write_json(state_path(root, "approvals", wanted + ".json"), record)
        clear_scan_memo()
        _g("log_approval")(root, event, plan, record["approved_at"], checkpoint)
        if not plan.get("freeze") and plan.get("kind") != "amendment":
            _g("set_planning_line")(root, plan["text"], wanted, record["approved_at"], config)
        ledger = state_path(root, "script-pins", wanted + ".json")  # approving again re-baselines
        if os.path.isfile(ledger):
            os.remove(ledger)
        listing = _g("listing")
        message = ("lucid-lab: plan {} approved. Gated runs whose paths appear in that plan "
                   "may run for {} h. {}{}".format(
                       wanted, config["approval_hours"],
                       "Pinned inputs: {}.".format(listing(pins)) if pins else "No inputs pinned.",
                       " Pinned scripts: {}.".format(listing(scripts)) if scripts else ""))
        if plan.get("freeze"):
            message = ("lucid-lab: plan {} frozen: the scripts as reviewed are pinned ({}). Run the plan's "
                       "steps again under this approval, then verify. Edits after this re-pin with a notice, as "
                       "before.".format(wanted, listing(scripts)))
        if not event.get("session_id"):  # runs are matched by session, so this approval cannot authorize one
            message = ("lucid-lab: plan {} is recorded, but this event carried no session id, so no gated run "
                       "can be authorized by it: a run is matched to its approval by session. Approve again from a "
                       "session that carries one.".format(wanted))
        if steps_notice:
            message += " " + steps_notice
    return {"systemMessage": message,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": message}}
