"""lucid-lab plan-approval gate for Claude Code, Codex, and OpenCode hooks.

Usage (from hooks/hooks.json): gate.py stop | prompt | tool | post
Reads the hook JSON on stdin. Stdlib-only; runs on Python 3.12+.

Active only in a repository with .lucid-lab/gate.json. It never emits
"allow": a command passes by the hook staying silent, so the user's own
permission prompts still apply. It catches mistakes; it is not security.

The Stop hook also pins the files on a plan's `Inputs:` line; the tool hook
blocks a launch whose pinned inputs changed; the post hook appends one run
receipt per gated run to .lucid-lab/receipts.jsonl.

After `hints on`, the prompt and Stop hooks also suggest the command to run next.
`gate off` silences every hook in the repository until `gate on`; `/goal <condition>` silences them for
that session until Claude Code reports the goal met or failed, or `/goal clear`.
"""

import collections
import contextlib
import fnmatch
import glob
import importlib.util
import json
import math
import os
import posixpath
import re
import shlex
import sys
import time
import tomllib

# Sibling modules resolve even when this file is loaded by path.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# Extracted helper modules live alongside gate.py; every public name is re-exported here so
# external callers (`verify.py`, `track_changes.py`, `guardrails.py`, `harness.py`, `goal_bridge.py`,
# `focus.py`, `companions.py`, tests) keep working unchanged.
from shellwords import (  # noqa: F401
    CD_LEAD, COMPOUND_CLOSE, COMPOUND_OPEN, CONTAINERS, DIRECT_LAUNCHERS, DURATION, HEAD_SKIP, LAUNCHERS, LOADS_FOLDER,
    MYCELIUM_SEES, NON_EXEC, PATHLIKE, PAYLOAD_FLAGS, PIPES, PLUGIN_ROOT_VAR, PY_IMPORT, RUNNERS,
    SBATCH_FLAGS, SCRIPT_EXT, SHELL_C, SHELLS, STRING_IMPORT, VALUE_FLAGS, WRAPPER_FLAGS, WRAPPER_OPERANDS, WRAPPER_OPTIONS,
    WRAPPER_PAIRS, WRAPPERS,
    FunctionScopes, UnknownFolder, Word, ansi_literal, bundled_option, cd_target, command_words, definition_name,
    expand_user, fed_segments, gated_rel, imported_modules, is_assignment, is_separator, lead_end, module_files,
    move_folder, moved, operand_exists, option_width, paths_in_text, physical_join, pipe_stage, read_scripts,
    reads_code, repo_relative,
    sbatch_script_named, scoped_segments, script_chdir, segments, shell_payload, split_option, substitutions, tokenize,
    wrapper_text)
from plantable import (  # noqa: F401
    MAX_SCRIPT_PINS, SOURCE_CITATION, TABLE_ROW, TABLE_RULE, covered_scripts, names_command, path_in_plan,
    plan_grants, plan_paths, plan_paths_in, plan_rows, plan_table, table_cells)
from config_schema import (  # noqa: F401
    CONFIG_CHECKS, CONFIG_RULES, DEFAULTS, PRESETS, _number, _strings, _whole, effective_config, load_config)
from shell_writes import (  # noqa: F401
    CHDIR_FLAGS, HOST_CLIS, HOST_LEADERS, INLINE_CODE, LEGACY_STATE_WORD, PATCH_TARGET, PURE_CALLS,
    SHELL_PATCH_TARGET, STATE_WORD, WRITE_ALL, WRITE_CODE, WRITE_CONTENT, WRITE_LAST,
    after_word, binds_state, consent_phrases, flag_values, git_wipes_state, hands_consent_to_host, job_cwd,
    literal_values, names_state, option_cwd, segment_writes, shell_patch_writes_state, state_head, stdin_cwd,
    string_literals, writes_legacy_state, writes_state, written_text)
import stateio
import watchdog
import pinning as _pinning
from pinning import (  # noqa: F401
    DIFF_LINES, MAX_FOLDER_FILES, MAX_SNAPSHOT, NUMBER,
    approved_script, changed_pins, current_script_pin, describe, diff_counts, diff_numbers, fingerprint,
    folder_fingerprint, hash_budget, keep_snapshot, method, notebook_code, number_lines, pin_changes, pin_inputs,
    pin_lines, pin_scripts, plan_inputs, plan_numbers, read_repins, repin_notice, repin_scripts, script_change,
    script_diff, script_lines, script_pinning, script_state, script_text, sha256, sha256_file, unchanged,
    unread_lines)
import cards as _cards
from cards import (  # noqa: F401
    ABS_PATH, APPROVE_WORDS, CARD_CELL, CARD_PREFIX, CARD_STEPS, CARD_WIDTH, CARD_WRAP, CONTROL, DONE_MARK,
    EVIDENCE_HEAD, EVIDENCE_TAG, EXPRESSION, FACTS_LINE, FLAG_WORDS, FREEZE_DIFF_LINES, FREEZE_DIFF_TOTAL,
    FREEZE_MAX_SCRIPTS, GAPS_SECONDS, INPUTS_LINE, LINT_EXT, LINT_SECONDS, LISTED, MAX_OUTPUT_WORDS, MAX_PATH_LINE,
    MAX_PATHS, OBJECTIVE_LINE, OUTPUTS_LINE, OUTPUT_BRACES, OUTPUT_SHORTHAND, OUTPUT_WORD, PATTERN, QUESTION_LINE,
    QUOTE_END, TAG_WORD, UNIGNORED,
    amendment_card, approval_card, baseline_lines, baseline_plan, bullets, card_goal, card_question, clean,
    closing_quote, compare_rows, comparison_text, coverage_gaps, coverage_text, cut_words, evidence_flags,
    expand_braces, first_sentence, fit, freeze_card, freeze_entry, freeze_moved, freeze_state, gaps_now,
    invalid_card, invocation_note, lint_bullets, lint_gap_applies, lint_gap_text, lint_summary, names,
    names_plain, needs_confirm, objective_text, output_lines, output_words, overlap_findings, overlap_lines,
    overlap_summary, path_note, plain_output_words, plan_blocks, procedure_card, prose_check, prose_only,
    quoted_problem, read_inputs, read_outputs, read_outputs_notes, recorded_script, row_key, scope_lines,
    shared_prefix, short_runs, shorthand_line, source_tag, split_quoted, state_unignored, validation_denial,
    validation_lines)
import prompt_router as _prompt_router
from prompt_router import (  # noqa: F401
    APPROVE, APPROVE_RESUME, CARD_ASK, CONFIRM_WRITE, EXPLORE_GRANT, FREEZE, GATE_TOGGLE, GOAL, GOAL_CLEAR,
    GOAL_TAIL_BYTES, HINTS_TOGGLE, NAMES_MYCELIUM, NEAR_COMMAND, PROMPT_HINTS, SCRIPTS_PINNED_FROM, SEND_PACKET,
    VERIFY_WRITE, WRITE_CONSENT_HOURS,
    confirm_denial, explore_granted, explore_scope_of, goal_ended, goal_pause, grant_path, hints_on, log_explore,
    make_explore_scope, on_prompt, packet_consent, pending_writes, plan_ready, prompt_commands, prompt_hint,
    resume_approval, where_card, write_consent)

_SELF = sys.modules.get(__name__)
if _SELF is not None:
    _pinning._bind(_SELF)
    _cards._bind(_SELF)
    _prompt_router._bind(_SELF)

STATE_DIR = ".lucid-lab"
SCHEMA_VERSION = 1  # integer marker on the frozen records this file writes (RC-23); readers never require it
VERIFY_STATUS_PREFIX = b"Verify status"
SCAN_SECONDS = 5  # reading approvals; the PreToolUse hook is killed at 10 s. gate.json `scan_seconds` sets it
SCAN_SECONDS_DEFAULT = 5
SCAN_SECONDS_MAX = 8  # the hook is killed at 10 s; leave room to answer
TOOL_HASH_SECONDS = 8  # pin re-checks in one PreToolUse call, whatever `pin_seconds` says: a killed hook lets the call through
SCAN_MEMO = {}  # one approvals scan per process and folder state; every approval write path clears it
SCAN_NOTE = {}  # what the last timed-out scan saw, for the SCAN_TIMEOUT message
LAUNCH_SECONDS = 24 * 3600  # a launch record older than this belongs to a call that never reported back
EXPLORE_VAR = "LUCID_LAB_EXPLORE"
EXPLORE_VARS = (EXPLORE_VAR, "MYCELIUM_EXTRA_EXPLORE")  # the pre-rename name still marks an explore run
CHECKERS = ("lint.py", "qualifier_check.py", "validate_ledger.py")  # lucid-writer's read-only prose/ledger checkers
PROSE_EXT = (".qmd", ".rmd", ".md", ".tex", ".txt")  # what they are run on
HANDOFF_TOKENS = 120000  # context size at which the Stop hint suggests a handoff
PLAN_STATUS = re.compile(
    r"^[\s>*_`]*plan status[\s*_`]*:[\s*_`]*(READY_WITH_ASSUMPTIONS|READY|DECISION_REQUIRED)[\s*_`.]*$",
    re.IGNORECASE | re.MULTILINE)
MAX_OBSERVED_OUTPUTS = 200  # declared output files watched around one launch; more and the observation is skipped
LOCKFILES = ("renv.lock", "pixi.lock", "uv.lock", "poetry.lock", "Pipfile.lock", "conda-lock.yml",
             "environment.yml", "environment.yaml", "requirements.txt", "Manifest.toml")
ENV_LINE = re.compile(
    r"^\s*(module\s+(load|add|purge|use|restore)\b|(conda|mamba|micromamba)\s+activate\b"
    r"|(source|\.)\s+\S*activate\b|pixi\s+(run|shell)\b|(apptainer|singularity)\s+(exec|run|shell)\b"
    r"|export\s+(PATH|PYTHONPATH|R_LIBS\w*|CONDA_\w+)=)")
HOOK_ENV = ("CONDA_DEFAULT_ENV", "CONDA_PREFIX", "VIRTUAL_ENV", "PIXI_ENVIRONMENT_NAME")
JOB_ID = re.compile(r"Submitted batch job (\d+)")
PARSABLE_ID = re.compile(r"^[ \t]*(\d+)(?:;[\w.-]+)?[ \t\r]*$", re.MULTILINE)  # never `\s`: a run of newlines is quadratic
NF_RUN_NAME = re.compile(r"Launching [^\n]{0,300}?\[([a-z]+_[a-z]+)\]")  # bounded: a long line of `Launching` is quadratic
GIT_TIMEOUT = 3
# ---------------------------------------------------------------- setup

def find_root(cwd):
    path = os.path.abspath(cwd or ".")
    while True:
        if os.path.isfile(os.path.join(path, STATE_DIR, "gate.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def state_path(root, *parts):
    return os.path.join(root, STATE_DIR, *parts)


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def lint_tools(root):
    """(scilintr, rscript): the paths `gate_init.py --tools` recorded in .lucid-lab/tools.json,
    else the bare names, looked up on PATH."""
    tools = read_json(state_path(root, "tools.json"), {})
    tools = tools if isinstance(tools, dict) else {}
    return tools.get("scilintr") or "scilintr", tools.get("rscript") or "Rscript"


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "{}.{}.tmp".format(path, os.getpid())  # parallel hooks never share a temp file
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):  # a failed write leaves no partial temp file
            os.unlink(tmp)


def emit(payload):
    if payload:
        json.dump(payload, sys.stdout)
        sys.stdout.write("\n")


def safe_session(session_id):
    """A state-file name for a session id. Two ids that sanitise to one name must not share one file, so an id
    with a character outside [A-Za-z0-9_-] keeps a short hash of the exact id. A missing id is `unknown`: its
    state is shared by every session without one, which the approval message says rather than imply otherwise."""
    return stateio.safe_session(session_id)


def append_line(path, record):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    line = json.dumps(record, sort_keys=True) + "\n"
    prefix = ""
    try:  # a crash can leave a half-written last line; start a new one so this record is not swallowed
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b"\n":
                    prefix = "\n"
    except OSError:
        pass
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(prefix + line)


def listing(items, limit=10):
    items = list(items)
    return ", ".join(items[:limit]) + (" ..." if len(items) > limit else "")


# ---------------------------------------------------------------- command parsing

def classify(tokens, root, cwd, config):
    """Return (explore, gated_label or None, [gated repo paths], cwd) for one segment; cwd is the folder the
    command runs in, after any folder option of a wrapper (`env -C DIR`). If that folder cannot be resolved it
    is an UnknownFolder, and a script or gated command in it is read twice (relative to the outer folder and
    to the repo root): `.readings` of the returned folder lists the second reading."""
    result = _classify(tokens, root, cwd, config)
    folder = result[3]
    if not isinstance(folder, UnknownFolder) or result[1] == "recurse":
        return result
    other = _classify(tokens, root, UnknownFolder(root, folder.raw), config)
    found = [(r[1], r[2]) for r in (result, other) if r[1]]
    if not found:
        return result
    if len(found) == 2 and found[0] == found[1]:
        found.pop()
    return (result[0] or other[0], found[0][0], found[0][1], UnknownFolder(folder, folder.raw, found[1:]))


MYCELIUM_POINTER = re.compile(r"^\$\(cat\s+((?:\.\.?/)*)\.mycelium/plugin-root\)(?=/)")


def mycelium_pointer(value, root, cwd):
    """`$(cat .mycelium/plugin-root)/x`: Mycelium 0.10+ runs its own helpers through this pointer file. Read it, and
    return the path it names when that is an absolute folder outside the repository, like `${CLAUDE_PLUGIN_ROOT}/x`;
    otherwise return the word unchanged, so it stays an unresolved expansion."""
    found = MYCELIUM_POINTER.match(value)
    if not found:
        return value
    pointer = os.path.normpath(os.path.join(cwd, found.group(1), ".mycelium", "plugin-root"))
    if pointer != os.path.normpath(os.path.join(root, ".mycelium", "plugin-root")):
        return value
    try:
        with open(pointer, encoding="utf-8") as handle:
            target = handle.read(4096).strip()
    except (OSError, ValueError):
        return value
    if not os.path.isabs(target) or not os.path.isdir(target):
        return value
    inside = os.path.relpath(os.path.realpath(target), os.path.realpath(root))
    if inside == "." or not inside.startswith(".."):
        return value
    return target + value[found.end():]


class _PixiGap(Exception):
    """An unparseable or complex pixi.toml task that must be reported as an explicit gap, not a silent pass."""


def _find_pixi_manifest(root, cwd, manifest_arg=None):
    """Return (manifest_path, is_pyproject) or (None, False). Raises _PixiGap if an explicit manifest is missing."""
    base = str(cwd) if cwd else root
    if manifest_arg:
        target = os.path.normpath(os.path.join(base, expand_user(base, manifest_arg)))
        if os.path.isdir(target):
            for name, is_py in (("pixi.toml", False), ("pyproject.toml", True)):
                candidate = os.path.join(target, name)
                if os.path.isfile(candidate):
                    return candidate, is_py
            raise _PixiGap("manifest not found in {}".format(manifest_arg))
        if os.path.isfile(target):
            return target, os.path.basename(target) == "pyproject.toml"
        raise _PixiGap("manifest not found: {}".format(manifest_arg))
    cur = os.path.abspath(base)
    real_root = os.path.realpath(root)
    while True:
        pixi_toml = os.path.join(cur, "pixi.toml")
        if os.path.isfile(pixi_toml):
            return pixi_toml, False
        pyproject = os.path.join(cur, "pyproject.toml")
        if os.path.isfile(pyproject):
            try:
                with open(pyproject, "rb") as handle:
                    raw = handle.read(256 * 1024)
                if b"pixi" in raw:
                    return pyproject, True
            except OSError:
                pass
        if os.path.realpath(cur) == real_root:
            break
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None, False


def _pixi_tasks_map(pixi_cfg, env_name):
    """Collect task definitions from a parsed pixi config for the requested environment."""
    tasks = {}
    top = pixi_cfg.get("tasks")
    if isinstance(top, dict):
        tasks.update(top)
    features = pixi_cfg.get("feature") if isinstance(pixi_cfg.get("feature"), dict) else {}
    envs = pixi_cfg.get("environments") if isinstance(pixi_cfg.get("environments"), dict) else {}
    chosen_feats = []
    if env_name:
        env_spec = envs.get(env_name)
        if isinstance(env_spec, list):
            chosen_feats = [f for f in env_spec if isinstance(f, str)]
        elif isinstance(env_spec, dict) and isinstance(env_spec.get("features"), list):
            chosen_feats = [f for f in env_spec["features"] if isinstance(f, str)]
        if env_name in features and env_name not in chosen_feats:
            chosen_feats.append(env_name)
    elif isinstance(envs.get("default"), (list, dict)):
        env_spec = envs["default"]
        if isinstance(env_spec, list):
            chosen_feats = [f for f in env_spec if isinstance(f, str)]
        elif isinstance(env_spec.get("features"), list):
            chosen_feats = [f for f in env_spec["features"] if isinstance(f, str)]
    for feat in chosen_feats:
        ftasks = (features.get(feat) or {}).get("tasks") if isinstance(features.get(feat), dict) else None
        if isinstance(ftasks, dict):
            tasks.update(ftasks)
    return tasks


def resolve_pixi_task(tokens, task_idx, root, cwd):
    """Resolve `pixi [opts] run [opts] <task> [args...]` via pixi.toml / pyproject.toml.

    Returns:
      - None if the invocation is not a `pixi run` task (e.g. a non-run subcommand or an ungated command
        not defined in pixi.toml),
      - ("recurse", command_str, None, task_cwd) for a statically parseable task,
      - ("gap", task_name, reason, cwd) for an unparseable or complex pixi.toml task (explicit gap, never silent pass).
    """
    prefix = tokens[:task_idx]
    pixi_pos = next((j for j, t in enumerate(prefix) if os.path.basename(t) == "pixi"), None)
    if pixi_pos is None or "run" not in prefix[pixi_pos + 1:]:
        return None
    task_name = tokens[task_idx]
    extra_args = tokens[task_idx + 1:]
    opts = prefix[pixi_pos + 1:]
    manifests = flag_values(opts, ("--manifest-path",))
    envs = flag_values(opts, ("-e", "--environment"))
    cli_cwds = flag_values(opts, ("--cwd",))
    try:
        manifest, is_pyproject = _find_pixi_manifest(root, cwd, manifests[-1] if manifests else None)
    except _PixiGap as gap:
        return ("gap", task_name, str(gap), cwd)
    if not manifest:
        return None
    manifest_dir = os.path.dirname(manifest)
    try:
        with open(manifest, "rb") as handle:
            data = tomllib.loads(handle.read().decode("utf-8", "replace"))
    except (OSError, tomllib.TOMLDecodeError) as err:
        return ("gap", task_name, "unparseable {}: {}".format(os.path.basename(manifest), type(err).__name__), cwd)
    pixi_cfg = (data.get("tool") or {}).get("pixi") if is_pyproject else data
    if not isinstance(pixi_cfg, dict):
        return None
    tasks = _pixi_tasks_map(pixi_cfg, envs[-1] if envs else None)
    if task_name not in tasks:
        return None

    def has_template(text):
        return "{{" in text or "{%" in text

    def expand(name, seen):
        if name in seen or len(seen) >= 8:
            raise _PixiGap("cyclic or deeply nested depends-on")
        if name not in tasks:
            raise _PixiGap("unknown depends-on task {!r}".format(name))
        spec = tasks[name]
        if isinstance(spec, str):
            if has_template(spec):
                raise _PixiGap("Jinja template in task {!r}".format(name))
            return [(spec, manifest_dir)]
        if not isinstance(spec, dict):
            raise _PixiGap("unsupported task definition for {!r}".format(name))
        if spec.get("args"):
            raise _PixiGap("parameterized args in task {!r}".format(name))
        raw_cwd = spec.get("cwd")
        if raw_cwd is not None:
            if not isinstance(raw_cwd, str) or has_template(raw_cwd):
                raise _PixiGap("dynamic cwd in task {!r}".format(name))
            task_dir = move_folder(manifest_dir, raw_cwd)
        else:
            task_dir = manifest_dir
        deps = spec.get("depends-on") if "depends-on" in spec else spec.get("depends_on")
        cmds = []
        if deps is not None:
            if isinstance(deps, str):
                deps = [deps]
            if not isinstance(deps, list):
                raise _PixiGap("complex depends-on in task {!r}".format(name))
            for dep in deps:
                if not isinstance(dep, str) or has_template(dep):
                    raise _PixiGap("complex depends-on entry in task {!r}".format(name))
                cmds.extend(expand(dep, seen | {name}))
        cmd = spec.get("cmd")
        if cmd is not None:
            if isinstance(cmd, str):
                if has_template(cmd):
                    raise _PixiGap("Jinja template in task {!r}".format(name))
                cmds.append((cmd, task_dir))
            elif isinstance(cmd, list) and all(isinstance(x, str) for x in cmd):
                if any(has_template(x) for x in cmd):
                    raise _PixiGap("Jinja template in task {!r}".format(name))
                cmds.append((" ".join(shlex.quote(x) for x in cmd), task_dir))
            else:
                raise _PixiGap("unparseable cmd in task {!r}".format(name))
        if not cmds:
            raise _PixiGap("empty or unsupported task {!r}".format(name))
        return cmds

    try:
        expanded = expand(task_name, set())
    except _PixiGap as gap:
        return ("gap", task_name, str(gap), cwd)
    if extra_args:
        last_cmd, last_dir = expanded[-1]
        expanded[-1] = (last_cmd + " " + " ".join(shlex.quote(a) for a in extra_args), last_dir)
    if cli_cwds:
        return ("recurse", " && ".join(c for c, _ in expanded), None, cwd)
    dirs = {d for _, d in expanded}
    if len(dirs) == 1:
        return ("recurse", " && ".join(c for c, _ in expanded), None, expanded[0][1])
    parts = ["(cd {} && {})".format(shlex.quote(str(d)), c) for c, d in expanded]
    return ("recurse", " && ".join(parts), None, cwd)


def _classify(tokens, root, cwd, config, info=None):
    """`info`, if given, gets "head": the index of the program in `tokens` once wrappers and assignments are skipped."""
    explore = False
    i = 0
    while i < len(tokens) and (tokens[i] in HEAD_SKIP or is_assignment(tokens[i])):
        if tokens[i] in [v + "=1" for v in EXPLORE_VARS]:
            explore = True
        step = 2 if tokens[i] == "function" else 1  # `function NAME { ...`: the name is not the command
        if is_assignment(tokens[i]) and tokens[i].count("`") % 2:  # x=`cmd args`: the words up to the closing backtick
            step = next((j - i + 1 for j in range(i + 1, len(tokens)) if "`" in tokens[j]), 1)  # are its value
        i += step
    previous, wrapper, unknown = "", None, False
    lead, shell_mode = 0, False  # operands still to skip before the command; `sudo -s CMD`: CMD is shell text
    while i < len(tokens):
        word = os.path.basename(tokens[i])
        if word == "command" and tokens[i + 1:i + 2] in (["-v"], ["-V"]):
            return explore, None, [], cwd  # looks the name up, runs nothing
        if wrapper_text(tokens, i) is not None:  # `su USER -c CMD`, `flock LOCK -c CMD`: CMD is shell text
            return explore, "recurse", [wrapper_text(tokens, i)], cwd
        flag, inline = split_option(tokens[i], WRAPPER_OPTIONS.get(wrapper, ((), ()))[0])
        letters = ""
        if not flag:  # `sudo -nu bob CMD`: flags bundled in front of an option with a value
            letters, flag, inline = bundled_option(tokens[i], wrapper)
        if wrapper in ("mpirun", "mpiexec") and tokens[i] == ":":  # MPMD: `mpirun -n 4 : -n 2 CMD`
            previous, unknown, i = "", False, i + 1
            continue
        if flag:  # a known option of the wrapper: its value is not the command
            step = option_width(wrapper, flag, inline)
            if wrapper == "sudo" and letters and set(letters) & set("si"):
                shell_mode = True  # `sudo -iu bob CMD`: CMD is shell text
            value = inline if inline is not None else (tokens[i + 1] if i + 1 < len(tokens) else None)
            if wrapper == "taskset" and flag in ("-c", "--cpu-list"):
                lead = 0  # `taskset -c LIST CMD`: the list was the option's value, no mask comes before CMD
            if wrapper == "env" and flag in ("-S", "--split-string") and value:
                return explore, "recurse", [" ".join([value] + tokens[i + step:])], cwd
            if value and flag in WRAPPER_OPTIONS[wrapper][1]:
                cwd = move_folder(cwd, value)
            previous, unknown, i = "", False, i + step
            continue
        if shell_mode and not tokens[i].startswith("-") and not is_assignment(tokens[i]):
            return explore, "recurse", [" ".join(tokens[i:])], cwd
        if (lead and not tokens[i].startswith("-") and not is_assignment(tokens[i]) and word not in WRAPPERS
                and not RUNNERS.match(word) and word not in config["gated_commands"]):
            lead, i = lead - 1, i + 1  # `flock LOCK CMD`, `chroot ROOT CMD`: the operand is not the command
            continue
        if word in CONTAINERS:  # `singularity exec --bind a:b IMG python3 x.py`: read the command after the image
            for j in range(i + 1, len(tokens)):
                if RUNNERS.match(os.path.basename(tokens[j])) or os.path.basename(tokens[j]) in config["gated_commands"]:
                    import shlex
                    return explore, "recurse", [" ".join(shlex.quote(t) for t in tokens[j:])], cwd
            return explore, None, [], cwd
        if (RUNNERS.match(word) or word in config["gated_commands"] or word in ("eval", "find", "tmux", "ssh", "trap")
                or re.search(r"[$`]", tokens[i]) and "/" not in tokens[i]):  # `$p x.py`: an unresolved command
            break
        if "/" in tokens[i] and not is_assignment(tokens[i]) and not (
                word in WRAPPERS and gated_rel(root, cwd, tokens[i], config) is None):
            break  # a path, unless it is an assignment value or names a wrapper (`/usr/bin/env`)
        if (word in WRAPPERS or tokens[i].startswith("-") or
                (previous in VALUE_FLAGS and previous not in WRAPPER_FLAGS.get(wrapper, ()))
                or tokens[i].isdigit() or DURATION.match(tokens[i])
                or is_assignment(tokens[i])):
            if tokens[i] in [v + "=1" for v in EXPLORE_VARS]:
                explore = True
            if word in WRAPPERS and word != "run":
                wrapper, lead = word, WRAPPER_OPERANDS.get(word, 0)
            if wrapper == "sudo" and tokens[i] in ("-s", "--shell", "-i", "--login"):
                shell_mode = True
            # an option may take the next word as its value; `-oL` carries its own, and `--x=v` too
            unknown = (wrapper is not None and tokens[i].startswith("-") and "=" not in tokens[i]
                       and tokens[i] not in WRAPPER_FLAGS.get(wrapper, ())
                       and (tokens[i].startswith("--") or len(tokens[i]) == 2))
            previous = tokens[i]
            i += 1
            continue
        # a word after an option this reader does not know may be that option's value: skip it
        # when a runner or gated command follows with no other option between (`grep -rn python x/`
        # is a grep, not a hidden python), rather than call the segment ungated
        if unknown:
            later = [j for j, t in enumerate(tokens[i + 1:], i + 1)
                     if RUNNERS.match(os.path.basename(t)) or os.path.basename(t) in config["gated_commands"]]
            if later:  # the wrapper's unknown options held values; the runner after them is the command
                unknown, i = False, later[0]
                continue
        launched = unknown_launcher(tokens, i, config)
        if launched:
            return explore, "recurse", [launched], cwd
        if wrapper == "pixi":
            pixi_res = resolve_pixi_task(tokens, i, root, cwd)
            if pixi_res is not None:
                kind, payload, detail, task_cwd = pixi_res
                if kind == "recurse":
                    return explore, "recurse", [payload], task_cwd
                return explore, "pixi", ["pixi-task:{} ({})".format(payload, detail)], task_cwd
        return explore, None, [], cwd
    if i >= len(tokens):
        return explore, None, [], cwd
    head, rest = tokens[i], tokens[i + 1:]
    if info is not None:
        info["head"] = i
    word = os.path.basename(head)
    paths = []
    def script_rel(token, direct=False):
        if not isinstance(cwd, UnknownFolder):
            return gated_rel(root, cwd, token, config)
        # in an unknown folder any script counts, not only one under a gated path: the folder may be one
        return repo_relative(root, cwd, token) if direct or SCRIPT_EXT.search(token) else None
    # the plugin's launcher (`sh <plugin>/hooks/py.sh|llpy [--hook] ARGS`) runs `python3 ARGS`; a gated py.sh stays a script.
    # This plugin's own hooks/ll runs only its subcommands, so only what ll_runs finds in the call is a run.
    # Any other file can be named hooks/ll: `[sh] <dir>/hooks/ll ARGS` is read as `python3 cli.py ARGS`.
    operands = rest
    while word in SHELLS and operands and SHELL_OPTIONS.match(operands[0]):
        operands = operands[1:]  # `sh -e <dir>/hooks/ll ARGS`
    launcher = operands[0] if word in SHELLS and operands else head
    cli = next((k for k, t in enumerate(rest) if os.path.basename(t) == "cli.py" and own_launcher(cwd, t, "cli.py")),
               None) if RUNNERS.match(word) or word == "llpy" else None  # `llpy <plugin>/hooks/cli.py ARGS`
    args = None
    if own_launcher(cwd, launcher) or (os.path.basename(launcher) == "ll"
            and os.path.basename(os.path.dirname(launcher)) == "hooks" and not script_rel(launcher)):
        args = operands[1:] if word in SHELLS else rest
    elif cli is not None:
        args = rest[cli + 1:]
    if args is not None:
        paths = ll_runs(tokens[:i], args, cwd, script_rel)
    if own_launcher(cwd, launcher) and operands is rest:
        return explore, ("ll" if paths else None), paths, cwd
    if word in SHELLS and rest and os.path.basename(rest[0]) in LAUNCHERS and not script_rel(rest[0], True):
        word, rest = "python3", rest[2:] if rest[1:2] == ["--hook"] else rest[1:]
    elif (os.path.basename(launcher) == "ll" and os.path.basename(os.path.dirname(launcher)) == "hooks"
            and not script_rel(launcher)):
        word, rest = "python3", [os.path.join(_HERE, "cli.py")] + (operands[1:] if word in SHELLS else rest)
    # the same launcher called directly (`<plugin>/hooks/llpy ARGS`, no `sh`: the form Mycelium's detector ignores)
    elif word == "llpy" and not script_rel(head, True):
        word, rest = "python3", rest[1:] if rest[:1] == ["--hook"] else rest
    for j, token in enumerate(rest):
        if token == "<" and j + 1 < len(rest):
            rel = gated_rel(root, cwd, rest[j + 1], config)
            if rel:
                paths.append(rel)
    if word in config["gated_commands"]:
        wraps = [t.split("=", 1)[1] for t in rest if t.startswith("--wrap=")]
        wraps += [rest[j + 1] for j, t in enumerate(rest) if t == "--wrap" and j + 1 < len(rest)]
        # sbatch's job folder (`-D DIR`, `--chdir DIR`) is where the job runs, not code it runs.
        folder = [j + 1 for j, t in enumerate(rest) if word == "sbatch" and t in ("-D", "--chdir")]
        # only an operand that names something on disk can be code: option values (`--cores 1`), redirect pieces
        # (`2`, `>&1`), Snakemake rule names and `--config k=v` pairs name none and are not unplanned scripts.
        # An unresolved folder keeps the old reading, as any operand may be a script there.
        paths += [p for p in (gated_rel(root, cwd, t, config) for j, t in enumerate(rest)
                              if not t.startswith("-") and j not in folder
                              and (isinstance(cwd, UnknownFolder) or operand_exists(cwd, t))) if p]
        return explore, word, paths + ["wrap:" + w for w in wraps], cwd
    if word == "eval":  # `eval "python analysis/x.py"`: the arguments are the command, as writes_state reads them
        return explore, "recurse", [" ".join(rest)], cwd
    if word == "trap":  # `trap 'python analysis/x.py' EXIT`: the first operand is a command line the shell runs later
        operands = [t for t in rest if t != "--"]
        while operands and operands[0].startswith("-") and operands[0] != "-":  # `-p`, `-l`: they list traps
            operands.pop(0)
        if operands and operands[0] != "-" and not operands[0].isdigit():
            return explore, "recurse", [operands[0]], cwd
        return explore, None, [], cwd
    if word == "find":  # `find DIR -exec CMD {} \;`: CMD runs once per file; `{}` is an operand the gate cannot resolve
        for k, token in enumerate(rest):
            if token in ("-exec", "-execdir", "-ok", "-okdir"):
                payload = [t for t in rest[k + 1:] if t != "+"]
                return explore, "recurse", [" ".join(payload)], cwd
        return explore, None, [], cwd
    if word == "tmux" and rest:  # the shell command is the last operand of a session, window or pane command
        if rest[0] in ("new", "new-session", "new-window", "neww", "split-window", "splitw", "respawn-pane",
                       "respawn-window", "send-keys", "send"):
            operands, skip = [], False
            for token in rest[1:]:
                if skip:
                    skip = False
                elif token.startswith("-"):
                    skip = token in ("-s", "-n", "-t", "-c", "-x", "-y", "-e", "-F", "-f", "-S", "-N", "-l")
                elif token not in ("Enter", "C-m", "KPEnter"):
                    operands.append(token)
            if operands:
                return explore, "recurse", [" ".join(operands) if rest[0] in ("send-keys", "send") else operands[-1]], cwd
        return explore, None, [], cwd
    if word == "ssh" and rest:  # `ssh HOST CMD...`: on a shared filesystem CMD names this repository's paths
        skip = False
        for k, token in enumerate(rest):
            if skip:
                skip = False
            elif token.startswith("-"):
                skip = len(token) == 2 and token[1] in "pliocJFLRDWbcmeESQB"
            else:  # the host
                return (explore, "recurse", [" ".join(rest[k + 1:])], cwd) if rest[k + 1:] else (explore, None, [], cwd)
        return explore, None, [], cwd
    if re.match(r"^(\$\(.*\)|`.*`)$", head, re.S):  # `$(cat analysis/run.sh)`: what the command prints runs as shell code
        fed = [r for inner in substitutions(head) for r in read_scripts(root, cwd, inner, config)]
        if fed:
            return explore, "bash", fed, cwd
    if re.search(r"[$`]", head) and "/" not in head:  # `$p analysis/x.py`: an unresolved command on a gated script
        named = [r for r in (gated_rel(root, cwd, t, config) for t in rest) if r and SCRIPT_EXT.search(r)]
        if named:
            return explore, head, named, cwd
    if RUNNERS.match(word):
        positional = None
        skip = False
        # `PYTHONPATH=analysis python3 -c 'import a'`: the shell puts those folders on the module search path
        search = [d for t in tokens[:i] if t.startswith("PYTHONPATH=") for d in t.split("=", 1)[1].split(":") if d]
        if word.startswith("python") and not search:
            script = next((t for t in rest if t not in ("-I", "-B", "-E", "-P", "-s", "-S", "-u")), None)
            if (script and read_only_checker(root, cwd, script)
                    and not any(re.search(r"\$\(|`|[<>]\(", t) for t in rest)
                    and all(prose_or_ungated(root, cwd, t, config) for t in rest[rest.index(script) + 1:])):
                return explore, None, [], cwd  # its operands and stdin are prose it reads
        for j, token in enumerate(rest):
            if skip:
                skip = False
                continue
            if token.startswith("<(") and token.endswith(")"):  # `bash <(cat analysis/run.sh)`: that output is the script
                paths += [r for inner in substitutions(token) for r in read_scripts(root, cwd, inner, config)]
                continue
            if token in ("<", ">", ">>", "<<", "<<-") or re.match(r"^\d?>&?\d*$", token):
                skip = token in ("<", ">", ">>", "<<", "<<-") or token.endswith(">")
                continue
            if word in SHELLS and re.match(r"^-[A-Za-z]*c[A-Za-z]*$", token) and shell_payload(rest, j) is not None:
                return explore, "recurse", [shell_payload(rest, j)], cwd
            if (token in ("-c", "-e", "--eval") or token == "<<<" and word not in SHELLS) and j + 1 < len(rest):
                paths += paths_in_text(root, cwd, rest[j + 1], config, search)
                skip = True
                continue
            if token == "-m" and j + 1 < len(rest):
                module = rest[j + 1]
                dotted = module.replace(".", "/")
                if word.startswith("python") and (module in config["gated_commands"]
                                                 or module.split(".")[0] in config["gated_commands"]):
                    return explore, module.split(".")[0], paths, cwd  # `python -m snakemake` runs the gated tool
                rel = gated_rel(root, cwd, dotted + ".py", config) or gated_rel(root, cwd, dotted, config)
                if rel:
                    paths.append(rel)
                paths += [r for r in module_files(root, cwd, dotted, config, search) if r not in paths]
                skip = True
                continue
            value = token.split("=", 1)[1] if token.startswith("-") and "=" in token else token
            if token.startswith("-") and value == token:
                continue
            first = positional is None and not token.startswith("-")
            if first:
                positional = token
            value = re.sub(r"^~-(?=/|$)", "$OLDPWD", value)  # `~-` is the previous folder, which the gate cannot resolve
            value = mycelium_pointer(value, root, cwd)
            rel = script_rel(value)
            if (rel is None and (first or SCRIPT_EXT.search(value)) and (re.search(r"[$`]", value) or value == "{}")
                    and not PLUGIN_ROOT_VAR.match(value)):
                # an operand the shell expands (`$f`, `$(ls ...)`) is unresolved: it is read as written, which no
                # plan covers, unless the expansion is `$PWD`/`$HOME`, which resolve
                value = re.sub(r"\$(?:\{(PWD|HOME)\}|(PWD|HOME)(?![A-Za-z0-9_]))",
                               lambda m: cwd if "PWD" in m.group(0) else os.path.expanduser("~"), value)
                rel = script_rel(value) if not (re.search(r"[$`]", value) or value == "{}") else (
                    repo_relative(root, cwd, value) or value)
            if rel and (first or SCRIPT_EXT.search(rel) or word in ("jupyter", "papermill", "quarto")):
                paths.append(rel)
        if word == "quarto" and positional in ("render", "preview") and any(r.endswith(".qmd") for r in paths) and all(
                static_quarto(root, r) if r.endswith(".qmd") else not SCRIPT_EXT.search(r) for r in paths):
            paths = []  # every document is markdown-engine (static_quarto) and nothing else is a script: nothing executes
        return explore, (word if paths else None), paths, cwd
    head = mycelium_pointer(head, root, cwd)
    if "/" in head and re.search(r"[$`]", head) and not PLUGIN_ROOT_VAR.match(head):
        # a script run through a variable (`"$PWD/analysis/x/run.sh"`, `$ROOT/analysis/x/run.sh`): `$PWD` and `$HOME`
        # resolve; any other variable is unresolved and is read as written when a gated path follows it
        value = re.sub(r"\$(?:\{(PWD|HOME)\}|(PWD|HOME)(?![A-Za-z0-9_]))",
                       lambda m: cwd if "PWD" in m.group(0) else os.path.expanduser("~"), head)
        rel = script_rel(value, True)
        if rel is None and re.search(r"[$`]", value):
            after = re.sub(r"^(?:\$\{[^}]*\}|\$\w+|`[^`]*`|\$\([^)]*\))", "", value).lstrip("/")
            if after != value and gated_rel(root, root, after, config):
                rel = repo_relative(root, cwd, value) or value
        return explore, (head if rel else None), ([rel] if rel else []), cwd
    rel = script_rel(head, "/" in head)
    return explore, (head if rel else None), ([rel] if rel else []), cwd


def unknown_launcher(tokens, i, config):
    """The command line an unknown program at tokens[i] launches, or None. A runner or gated command later in
    its words (`mpirun -n 4 python x.py`, `git bisect run python x.py`), or a runner inside a payload option's
    value (`su -c 'python x.py'`, `git rebase -x 'python x.py'`), is read as launched; a program in NON_EXEC
    runs none of its operands. This is C3 as the user settled it (roadmap 19, grill Q1 and Q5): a runner word or
    payload follows, or a program in DIRECT_LAUNCHERS names a script before any reader. Any other covered
    script straight after an unknown program is not read as run."""
    import shlex
    word = os.path.basename(tokens[i])
    rest = tokens[i + 1:]
    if word == "git":  # git runs a command only through these forms
        if rest[:2] == ["bisect", "run"]:
            return " ".join(shlex.quote(t) for t in rest[2:]) or None
        if rest[:2] == ["submodule", "foreach"]:
            return rest[-1] if len(rest) > 2 else None
        payload = [rest[k + 1] for k, t in enumerate(rest[:-1]) if t in ("-x", "--exec")]
        payload += [t.split("=", 1)[1] for t in rest if t.startswith("--exec=")]
        return payload[0] if payload and rest[:1] == ["rebase"] else None
    if word in NON_EXEC:
        return None
    for k, token in enumerate(rest):
        flag, inline = split_option(token, PAYLOAD_FLAGS)
        value = inline if inline is not None else (rest[k + 1] if flag and k + 1 < len(rest) else None)
        if value and any(RUNNERS.match(os.path.basename(t)) or os.path.basename(t) in config["gated_commands"]
                         for t in value.split()):
            return value
    for k, token in enumerate(rest):
        name = os.path.basename(token)
        if (RUNNERS.match(name) and name not in ("source", ".")) or name in config["gated_commands"]:
            return " ".join(shlex.quote(t) for t in rest[k:])
    if word in DIRECT_LAUNCHERS:
        if word == "perf" and rest[:1] in (["stat"], ["record"], ["trace"]):
            rest = rest[1:]  # perf's own subcommand, not a reader (`perf stat ./x.sh`)
        for k, token in enumerate(rest):
            if os.path.basename(token) in NON_EXEC:
                return None
            if not token.startswith("-") and SCRIPT_EXT.search(token):
                return " ".join(shlex.quote(t) for t in rest[k:])
    return None


def read_only_checker(root, cwd, token):
    """True for `lint.py`, `qualifier_check.py`, or `validate_ledger.py` of an installed lucid-writer plugin
    (Claude Code, Codex, Antigravity, OpenCode, or $LUCID_WRITER), outside the repository.
    All three only read their operands, so a report or ledger they check is data, not a run."""
    path = expand_user(cwd, token)
    if not os.path.isabs(path):
        if isinstance(cwd, UnknownFolder):
            return False
        path = os.path.join(cwd, path)
    path = os.path.realpath(path)
    if os.path.basename(path) not in CHECKERS or not os.path.isfile(path) or repo_relative(root, root, path):
        return False
    # Installed plugin root check: <root>/skills/lucid-writer/scripts/<checker>
    if os.path.basename(os.path.dirname(path)) != "scripts":
        return False
    skill_dir = os.path.dirname(os.path.dirname(path))
    plugin_root = os.path.dirname(os.path.dirname(skill_dir))
    for var in ("LL_LUCID_WRITER_ROOT", "LUCID_WRITER"):
        val = os.environ.get(var)
        if val and os.path.realpath(os.path.expanduser(val)) == plugin_root:
            return True
    homes = [os.environ.get("CLAUDE_CONFIG_DIR"), os.environ.get("CODEX_HOME"), "~/.claude", "~/.codex"]
    for home in homes:
        if not home:
            continue
        base = os.path.realpath(os.path.expanduser(home))
        for sub in (("plugins", "cache", "lucid-writer", "lucid-writer"), ("plugins", "lucid-writer")):
            cand = os.path.realpath(os.path.join(base, *sub))
            parts = os.path.relpath(path, cand).split(os.sep)
            if parts[0] != os.pardir and len(parts) >= 3 and parts[-2] == "scripts":
                return True
        try:
            with open(os.path.join(base, "plugins", "installed_plugins.json"), encoding="utf-8") as handle:
                plugins = json.load(handle).get("plugins", {})
            for key, entries in plugins.items():
                if key.split("@")[0] == "lucid-writer" and isinstance(entries, list):
                    for entry in entries:
                        inst = entry.get("installPath") if isinstance(entry, dict) else None
                        if inst and os.path.realpath(inst) == plugin_root:
                            return True
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    flat_bases = [
        os.environ.get("ANTIGRAVITY_CONFIG_DIR"),
        os.path.join(os.environ["GEMINI_CONFIG_DIR"], "config", "plugins") if os.environ.get("GEMINI_CONFIG_DIR") else None,
        os.path.join(os.environ["GEMINI_CONFIG_DIR"], "plugins") if os.environ.get("GEMINI_CONFIG_DIR") else None,
        os.environ.get("OPENCODE_CONFIG_DIR"),
        "~/.gemini/config/plugins",
        "~/.config/opencode/plugins",
        "~/.local/share/opencode/plugins",
    ]
    for base in flat_bases:
        if not base:
            continue
        expanded = os.path.realpath(os.path.expanduser(base))
        for cand in (os.path.join(expanded, "lucid-writer"), os.path.join(expanded, "plugins", "lucid-writer")):
            if os.path.realpath(cand) == plugin_root:
                return True
    return False


def own_launcher(cwd, token, name="ll"):
    """True when the token is this plugin's hooks/ll (or hooks/<name>) itself, by resolved path."""
    path = expand_user(cwd, token)
    if not os.path.isabs(path):
        if isinstance(cwd, UnknownFolder):
            return False
        path = os.path.join(cwd, path)
    return os.path.realpath(path) == os.path.realpath(os.path.join(_HERE, name))


# `ll` options whose value a subcommand executes (capture.py, gate_init.py, verify.py) or imports code from, and
# the variables it reads for the same. Their values count whatever the file is called.
EXEC_OPTIONS = ("--helper", "--python", "--rscript", "--scilintr", "--sacct", "--plugin-root")
EXEC_ENV = re.compile(r"^\w*(RSCRIPT|SCILINTR|PYTHON|HELPER|PLUGIN_ROOT|LUCID_CODER_ROOT)=")


def ll_runs(prefix, args, cwd, script_rel):
    """The gated files an `ll` call runs: the values of EXEC_OPTIONS and of the inline EXEC_ENV variables. No
    subcommand executes any other operand: it reads it, records it or takes it as a pattern or free text."""
    values = [t.split("=", 1)[1] for t in prefix if EXEC_ENV.match(t)]
    for k, token in enumerate(args):
        name, equals, value = token.partition("=")
        if is_exec_option(name):
            values += [value] if equals else args[k + 1:k + 2]
    found = []
    for value in values:
        value = re.sub(r"\$(?:\{(PWD|HOME)\}|(PWD|HOME)(?![A-Za-z0-9_]))",
                       lambda m: cwd if "PWD" in m.group(0) else os.path.expanduser("~"), value)
        if re.search(r"[$`]", value):  # unresolved, so read as written; a plugin root variable is no script
            found += [] if PLUGIN_ROOT_VAR.match(value + "/") else [value]
        elif "/" in value or SCRIPT_EXT.search(value) or operand_exists(cwd, value):  # else a PATH lookup
            found += [rel for rel in [script_rel(value, True)] if rel]
    return found


def is_exec_option(token):
    """`--helper`, or a prefix of it, which argparse also takes."""
    return len(token) > 2 and token.startswith("--") and any(o.startswith(token) for o in EXEC_OPTIONS)


def prose_or_ungated(root, cwd, token, config):
    """True for a checker operand that names no gated file, or a gated prose file. The checker is trusted by name
    and place only, in a cache the gate does not guard, so a gated script handed to it still counts as a run."""
    value = token.split("=", 1)[1] if token.startswith("-") and "=" in token else token.lstrip("<")
    if not value or value.startswith("-"):
        return True
    rel = gated_rel(root, cwd, value, config)
    return not rel or rel.lower().endswith(PROSE_EXT)


def static_quarto(root, rel):
    """True for a .qmd whose front matter says `engine: markdown` (no cell executes) with no `_quarto.yml`
    between it and the repository root (a project file can add pre-render scripts)."""
    if not rel.endswith(".qmd"):
        return False
    path = os.path.join(root, rel)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(4096)
    except OSError:
        return False
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", head, re.S)
    if not match or not re.search(r"^engine:\s*markdown\s*$", match.group(1), re.M):
        return False
    folder = os.path.dirname(path)
    while True:
        if os.path.exists(os.path.join(folder, "_quarto.yml")) or os.path.exists(os.path.join(folder, "_quarto.yaml")):
            return False
        if os.path.realpath(folder) == os.path.realpath(root) or os.path.dirname(folder) == folder:
            return True
        folder = os.path.dirname(folder)


def note_copies(tokens, root, cwd, config, copies):
    """Record the gated scripts one segment copies, moves, links or redirects out (`cp analysis/a.py /tmp/b.py`,
    `ln -s ../analysis/a.py scripts/z.py`, `cat analysis/a.py > /tmp/b.py`) in `copies`, keyed by the new path.
    Running the new path later in the same command is a run of the original; nothing tracks it across calls."""
    plain = tokens[next((k for k, t in enumerate(tokens) if not is_assignment(t)), len(tokens) - 1):]
    word = os.path.basename(plain[0])
    if RUNNERS.match(word) or word in config["gated_commands"]:
        return
    sources, dests = [], []
    if word in ("cp", "mv", "ln", "install"):
        operands, folder = [], None
        for k, t in enumerate(plain[1:], 1):
            if t in ("-t", "--target-directory") and k + 1 < len(plain):
                folder = plain[k + 1]
            elif t.startswith("--target-directory="):
                folder = t.split("=", 1)[1]
            elif not t.startswith("-") and (k < 2 or plain[k - 1] not in ("-t", "--target-directory")):
                operands.append(t)
        if folder is not None:
            sources, dests = operands, [folder]
        elif len(operands) >= 2:
            sources, dests = operands[:-1], [operands[-1]]
        symbolic = word == "ln" and any(t == "--symbolic" or re.match(r"^-[A-Za-z]*s[A-Za-z]*$", t) for t in plain[1:])
    else:
        symbolic = False
        for k, t in enumerate(plain[:-1]):
            if t in (">", ">>", ">|"):
                dests.append(plain[k + 1])
        sources = [t for t in plain[1:] if t not in dests]
    for dest in dests:
        target = os.path.normpath(os.path.join(cwd, expand_user(cwd, dest)))
        for source in sources:
            # a symbolic link's text is read from the link's folder; other copies read it from where they ran
            for base in ((os.path.dirname(target), cwd) if symbolic else (cwd,)):
                rel = gated_rel(root, base, source, config)
                if rel and SCRIPT_EXT.search(rel):
                    copies[target] = copies[os.path.join(target, os.path.basename(source))] = rel
                    break


def program_tokens(tokens, root, cwd, config):
    """The segment from its program on, wrappers and assignments skipped (`nohup bash`, `env X=1 sbatch`)."""
    info = {}
    _classify(tokens, root, cwd, config, info)
    return tokens[info["head"]:] if "head" in info else tokens


def analyse_command(command, root, cwd, config):
    """Yield (explore, label, paths, segment, tokens, cwd) for each gated segment."""
    bodies = []
    parts = list(scoped_segments(command, bodies))
    virtual_cwd, stack, dirs = cwd, [], []  # stack: folders saved on `(`; dirs: folders saved on `pushd`
    pythonpath, copies = "", {}  # PYTHONPATH exported so far; gated scripts copied to a path, for a later run of the copy
    feeds, functions = {}, FunctionScopes()  # feeds: segment index -> the texts piped into it
    for index, (tokens, opened, closed, own, before) in enumerate(parts):
        for _ in range(closed):
            virtual_cwd = stack.pop() if stack else virtual_cwd
        for _ in range(opened):
            stack.append(virtual_cwd)
        plain = command_words(tokens)  # `CDPATH=. cd DIR`, `then cd DIR`, `time cd DIR` move like `cd DIR`
        virtual_cwd = functions.visit(parts, index, plain, virtual_cwd)  # a `cd` in a function body stays there
        # `x=$(Rscript analysis/a.R)` runs that script, even in front of a `cd`; so does an unquoted heredoc body's
        for token in list(tokens) + [b for b in own if isinstance(b, Word)]:
            for inner in (token.subs if isinstance(token, Word) else substitutions(token)):
                for result in analyse_command(inner, root, virtual_cwd, config):
                    yield result
        if plain[0] == "cd":
            virtual_cwd = virtual_cwd if pipe_stage(parts, index) else cd_target(virtual_cwd, plain)  # a stage's `cd` stays in it
            continue
        if plain[0] in ("pushd", "popd") and pipe_stage(parts, index):
            continue  # a stage's `pushd` and `popd` stay in its subshell
        if plain[0] == "pushd":
            dirs.append(virtual_cwd)
            virtual_cwd = move_folder(virtual_cwd, "$OLDPWD") if len(plain) == 1 else cd_target(virtual_cwd, plain)
            continue
        if plain[0] == "popd":
            virtual_cwd = dirs.pop() if dirs else move_folder(virtual_cwd, "$OLDPWD")
            continue
        if all(is_assignment(t) for t in tokens) or plain[0] == "export":
            for t in tokens:
                if t.startswith("PYTHONPATH="):
                    pythonpath = t.split("=", 1)[1]
        ctokens = ["PYTHONPATH=" + pythonpath] + tokens if pythonpath else tokens  # what classify reads
        # code that arrives on stdin: a heredoc or a pipe into a shell or a runner reading `-`
        # a later segment reads this one's output only when a pipe joins them (`echo cmd | bash`, not `cat f; bash x`);
        # a subshell or group after the pipe reads it too (`echo cmd | (cd D; bash)`)
        program = program_tokens(tokens, root, virtual_cwd, config)  # `nohup bash <<EOF`, `sudo -u me bash`
        code = [(text, program) for text in own] if reads_code(program, virtual_cwd) else []
        if reads_code(program, virtual_cwd):  # `bash <<< "cmd"`: the here-string is the shell's stdin
            code += [(tokens[k + 1], program) for k, t in enumerate(tokens[:-1]) if t == "<<<"]
        for text in feeds.get(index, []):  # `echo cmd | (cd D; bash)`: the piped text is read in D
            if reads_code(program, virtual_cwd):
                code.append((text, program))
        for k in fed_segments(parts, index):
            feeds.setdefault(k, []).extend([" ".join(tokens[1:])] + list(own))
        for text, reader in code:
            for result in analyse_command(text, root, stdin_cwd(reader, text, virtual_cwd), config):
                yield result
        explore, label, paths, run_cwd = classify(ctokens, root, virtual_cwd, config)
        if label is None and before in ("|", "|&"):
            # a runner that names no script but is piped one (`cat analysis/x.py | python3 -`) is that script's
            # run; a heredoc or echoed text is another language's data, not read (see the tests)
            info = {}
            _classify(ctokens, root, virtual_cwd, config, info)
            head = os.path.basename(ctokens[info["head"]]) if "head" in info else ""
            if RUNNERS.match(head) and head not in SHELLS:
                fed = [r for r in (gated_rel(root, virtual_cwd, t, config) for t in parts[index - 1][0][1:]
                                   if SCRIPT_EXT.search(t)) if r]
                # `echo analysis/x.py | xargs python3 -V`: xargs appends the path, the flag ends the run first
                via_xargs = any(os.path.basename(t) in ("xargs", "parallel") for t in ctokens[:info["head"]])
                if fed and not (via_xargs and info_flag_only(head, runner_args(ctokens[info["head"] + 1:]))):
                    label, paths = head, fed
        if label is None and own:
            # a heredoc into a non-shell runner (`python3 - <<'EOF'`) is inline code, read like its `-c` form
            info = {}
            _classify(ctokens, root, virtual_cwd, config, info)
            head = os.path.basename(ctokens[info["head"]]) if "head" in info else ""
            if RUNNERS.match(head) and head not in SHELLS:
                fed = [r for body in own for r in paths_in_text(root, virtual_cwd, body, config)]
                if fed:
                    label, paths = head, fed
        if label is None:
            # a runner under `xargs`/`parallel` with no operand and no inline code takes its script from stdin,
            # which no plan can cover: read as an unresolved operand (docs/reference/gate.md, "Forms the gate does not trace")
            info = {}
            _classify(ctokens, root, virtual_cwd, config, info)
            if "head" in info:
                head = os.path.basename(ctokens[info["head"]])
                args = runner_args(ctokens[info["head"] + 1:])
                fed = any(os.path.basename(t) in ("xargs", "parallel") for t in ctokens[:info["head"]])
                # `echo analysis.x | xargs python3 -m`: a trailing -m/-c/-e takes its module or code from stdin too
                inline = ("-c", "-e", "-m", "--eval")
                if fed and RUNNERS.match(head) and not info_flag_only(head, args) and (
                        bool(args) and args[-1] in inline
                        or not any(not t.startswith("-") or t in inline for t in args)):
                    label, paths = head, []
        if label is None and copies:
            # a gated script copied, moved, linked or written out earlier in this command, then run from there
            info = {}
            _classify(ctokens, root, virtual_cwd, config, info)
            if "head" in info:
                head_token = ctokens[info["head"]]
                operands = [t for t in ctokens[info["head"] + 1:] if not t.startswith("-")]
                if not RUNNERS.match(os.path.basename(head_token)):
                    operands = [head_token]
                ran = [copies[d] for d in (os.path.normpath(os.path.join(virtual_cwd, expand_user(virtual_cwd, t)))
                                           for t in operands) if d in copies]
                if ran:
                    label, paths = os.path.basename(head_token), ran
        note_copies(tokens, root, virtual_cwd, config, copies)
        if label == "recurse":
            for inner in analyse_command(paths[0], root, run_cwd, config):
                yield (inner[0] or explore,) + inner[1:]
            continue
        wraps = [p[5:] for p in paths if p.startswith("wrap:")]
        paths = [p for p in paths if not p.startswith("wrap:")]
        for payload in wraps:  # an sbatch --wrap payload runs in the job's folder
            inner_cwd = job_cwd(tokens, run_cwd) if label == "sbatch" else run_cwd
            for inner in analyse_command(payload, root, inner_cwd, config):
                yield (inner[0] or explore,) + inner[1:]
        if label:
            yield explore, label, paths, " ".join(tokens), tokens, run_cwd


def runner_args(rest):
    """The arguments after a runner, without redirects: the `2` of `2>`, the operator and its target."""
    args, skip = [], False
    for k, t in enumerate(rest):
        if skip:
            skip = False
        elif re.match(r"^&?[<>]+&?$", t):
            skip = True
        elif not re.match(r"^&?[<>]", t) and not (
                t.isdigit() and k + 1 < len(rest) and re.match(r"^[<>]", rest[k + 1])):
            args.append(t)
    return args


def info_flag_only(head, args):
    """Whether a runner's arguments are one info flag, which ends the run before any script argument that
    `xargs` appends is read (checked: `python3 -V x.py`, `python3 -h x.py`, `bash --version x.sh`). Rscript and
    the other runners are not checked, and bash `-h` is the hashall option, so they stay unmatched."""
    return bool(re.match(r"^python[\d.]*t?$", head) and args in (["-V"], ["-VV"], ["-h"], ["--version"], ["--help"])
                or head == "bash" and args in (["--version"], ["--help"]))


DRY_RUN_TOKEN = re.compile(r"^-[pnrkqFfTa]*n[pnrkqFfTa]*$")  # the `-n` forms skills/new-analysis/templates/run.sh reads
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
UNRESOLVED = re.compile(r"[$`*?\[{]")  # `$X`, `${X}`, `$(...)`, backticks, globs, loop variables, find's `{}`
SHELL_OPTIONS = re.compile(r"^-[euxvEB]+$")  # bash/sh options that leave the script it runs unchanged


def dry_run_flag(args):
    """Whether a dry-run token stands among the arguments; after `--` a `-n` is a target, not the flag."""
    if "--" in args:
        args = args[:args.index("--")]
    return any(DRY_RUN_TOKEN.match(t) for t in args)


def dry_run_segment(label, paths, tokens, run_cwd, root, config):
    """Whether a gated segment is a true `-n` dry run the gate lets pass without a plan (UD-10): `snakemake`
    (the program, not a repo script of that name) with a dry-run token after its command word, or one `run.sh`
    (direct, or the first operand of a plain `bash`/`sh`) with a dry-run token after the script path. These
    never pass (the user closed them on 2026-12-01): an environment assignment before the command (run.sh
    execs `${SNAKEMAKE:-snakemake}`), a bash/sh option other than a plain one, and any token holding an
    expansion or glob that cannot be resolved. A wrapper's own `-n` (`srun -n 4 snakemake`) and bash's own `-n`
    (`bash -n run.sh`) do not count. `--dry-run` and `--dryrun` are not dry-run tokens here."""
    if isinstance(run_cwd, UnknownFolder) or any(UNRESOLVED.search(t) for t in tokens):
        return False
    if label == "snakemake":
        words = [j for j, t in enumerate(tokens) if os.path.basename(t) == "snakemake"]
        if not words or tokens[words[0]] != "snakemake" or any(ENV_ASSIGNMENT.match(t) for t in tokens[:words[0]]):
            return False
        return dry_run_flag(tokens[words[0] + 1:])
    if len(paths) != 1 or os.path.basename(paths[0]) != "run.sh":
        return False
    plain = command_words(tokens)
    if any(ENV_ASSIGNMENT.match(t) for t in tokens[:len(tokens) - len(plain)]):
        return False
    if os.path.basename(plain[0]) == "run.sh":
        rest = plain[1:]
    elif os.path.basename(plain[0]) in ("bash", "sh") and label in ("bash", "sh"):
        options = []
        for k, token in enumerate(plain[1:], 1):
            if not token.startswith("-"):
                break
            options.append(token)
        else:
            return False
        if os.path.basename(token) != "run.sh" or not all(SHELL_OPTIONS.match(o) for o in options):
            return False  # `bash -s`, `bash -c`, `bash -n`, `bash -o pipefail run.sh`: not read as a plain run
        rest = plain[k + 1:]
    else:
        return False
    return dry_run_flag(rest)


def single_shell_command(command, root, cwd, config):
    """Whether the shell's status and output belong to one command, including shell wrappers."""
    while True:
        operators = []
        tokenize(command, operators=operators)
        parts = list(segments(command))
        if len(parts) != 1 or "&" in operators:
            return False
        lead = 0
        while lead < len(parts[0]) and (parts[0][lead] in HEAD_SKIP or is_assignment(parts[0][lead])):
            lead += 1
        if {"!", "coproc"} & set(parts[0][:lead]):  # `! cmd` inverts the status, `coproc cmd` returns at once
            return False
        _, label, paths, _ = classify(parts[0], root, cwd, config)
        if label != "recurse":
            return True
        command = paths[0]


def mode_module():
    import mode
    return mode


# ---------------------------------------------------------------- approvals

class InvalidApproval(ValueError):
    pass


def valid_fingerprint(pin):
    if not isinstance(pin, dict):
        return False
    if pin.get("missing") is True or isinstance(pin.get("skipped"), str):
        return True
    if pin.get("folder") is True:
        return (isinstance(pin.get("files"), int) and pin["files"] >= 0
                and isinstance(pin.get("listing_sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", pin["listing_sha256"]) is not None)
    return (isinstance(pin.get("size"), int) and pin["size"] >= 0
            and isinstance(pin.get("mtime"), (int, float))
            and (not isinstance(pin["mtime"], float) or math.isfinite(pin["mtime"]))
            and ("mtime_ns" not in pin or isinstance(pin["mtime_ns"], int) and not isinstance(pin["mtime_ns"], bool))
            and ("sha256" not in pin or isinstance(pin["sha256"], str)
                 and re.fullmatch(r"[0-9a-f]{64}", pin["sha256"]) is not None))


def valid_pins(pins):
    return isinstance(pins, dict) and all(valid_fingerprint(pin) for pin in pins.values())


def read_approval(path):
    record = read_json(path, None)
    if (not isinstance(record, dict) or not isinstance(record.get("hash"), str)
            or not re.fullmatch(r"[0-9a-f]{8}", record["hash"])
            or not isinstance(record.get("plan"), str)
            or not isinstance(record.get("approved_at"), (int, float))
            or isinstance(record.get("approved_at"), bool)
            or record["approved_at"] < 0
            or isinstance(record["approved_at"], float) and not math.isfinite(record["approved_at"])
            or any(record.get(key) is not None and not valid_pins(record[key]) for key in ("pins", "scripts"))):
        raise InvalidApproval("lucid-lab gate: invalid approval state in {}. Restore the record "
                              "or move it aside before running; do not work around this block.".format(path))
    try:
        if not 1 <= time.localtime(record["approved_at"]).tm_year <= 9999:
            raise ValueError("year outside the supported calendar")
    except (OverflowError, OSError, ValueError):
        raise InvalidApproval("lucid-lab gate: invalid approval state in {}: timestamp outside the "
                              "supported calendar. Restore the record before running.".format(path))
    return record


def read_script_pins(root, digest):
    path = state_path(root, "script-pins", digest + ".json")
    pins = read_json(path, None) if os.path.isfile(path) else {}
    if not valid_pins(pins):
        raise InvalidApproval("lucid-lab gate: invalid approval state in {}. Restore the script pins "
                              "before running; do not work around this block.".format(path))
    return pins


def scan_limit(root, config=None, deadline=None):
    """Seconds one approvals scan may take. A patched `SCAN_SECONDS` wins (tests); else gate.json `scan_seconds`,
    clamped to 1..8 because the hook is killed at 10 s; else 5."""
    if SCAN_SECONDS != SCAN_SECONDS_DEFAULT:
        return watchdog.remaining(deadline, SCAN_SECONDS)
    if config is None:
        try:
            config = load_config(root)
        except (OSError, ValueError):
            config = {}
    value = config.get("scan_seconds", SCAN_SECONDS_DEFAULT)
    if not _number(value):
        value = SCAN_SECONDS_DEFAULT
    return watchdog.remaining(deadline, min(max(float(value), 1.0), float(SCAN_SECONDS_MAX)))


def clear_scan_memo():
    SCAN_MEMO.clear()


def scan_approvals(root, config, min_mtime=None, deadline=None):
    """The approval records in file-name order, or None when the time limit ran out (listing or reading).
    The limit covers the directory listing too. A corrupt file raises InvalidApproval. `min_mtime` skips files
    last written before it (`scan_mtime_filter`); None skips nothing. Memoized per process while the folder is
    unchanged; every approval write path clears the memo. Records are shared: do not change them."""
    folder = state_path(root, "approvals")
    limit = scan_limit(root, config, deadline=deadline)
    key = (root, min_mtime is not None)
    try:
        stamp = os.stat(folder).st_mtime_ns
    except OSError:
        stamp = None
    if limit > 0 and key in SCAN_MEMO and SCAN_MEMO[key][0] == stamp:
        return SCAN_MEMO[key][1]
    SCAN_NOTE.clear()  # only a scan that times out leaves a note
    start = time.time()
    deadline = start + limit
    seen, records = 0, []
    if os.path.isdir(folder):
        entries = []
        with os.scandir(folder) as listed:
            for entry in listed:
                if not entry.name.endswith(".json"):
                    continue
                seen += 1
                if time.time() >= deadline:
                    return scan_timed_out(root, config, seen, start)
                entries.append(entry)
        for entry in sorted(entries, key=lambda e: e.name):
            if time.time() >= deadline:
                return scan_timed_out(root, config, seen, start)
            if min_mtime is not None:
                try:
                    if entry.stat().st_mtime < min_mtime:
                        continue
                except OSError:
                    pass  # cannot tell its age: read it, so a bad file still denies
            records.append(read_approval(entry.path))
    if limit > 0:
        SCAN_MEMO[key] = (stamp, records)
    return records


def scan_timed_out(root, config, seen, start):
    hours = float((config or {}).get("approval_hours", DEFAULTS["approval_hours"]))
    SCAN_NOTE.update(root=root, files=seen, seconds=time.time() - start, hours=hours)
    return None


def active_approvals(root, config, session_id=None, deadline=None):
    """Approvals from the last `approval_hours`, or None if reading them ran out of time.
    Approval files are kept (verify reads old ones), so the folder only grows."""
    horizon = time.time() - float(config["approval_hours"]) * 3600
    # opt-in: a file untouched since well before the horizon cannot hold an active approval
    min_mtime = horizon - 86400 if config.get("scan_mtime_filter") is True else None
    records = scan_approvals(root, config, min_mtime, deadline=deadline)
    if records is None:
        return None
    return [record for record in records
            if record and record.get("approved_at", 0) >= horizon
            and (session_id is None or bool(session_id) and record.get("session_id") == session_id)]


def call_id(event):
    """The host's id for this tool call, or None (older hosts, synthetic callers)."""
    return event.get("tool_use_id") or event.get("tool_call_id") or event.get("call_id") or None


def launch_path(root, event):
    """Where one tool call's launch record lives: keyed by the host's call id, else by session and command."""
    call = call_id(event) or (event.get("tool_input") or {}).get("command", "")
    key = sha256(json.dumps([event.get("session_id"), call]).encode("utf-8")).hexdigest()[:16]
    return state_path(root, "launches", key + ".json")


def abandon_launch(folder, name, stamp):
    """Move a launch record that never reported back to launches/abandoned/: an incomplete attempt, kept."""
    kept = os.path.join(folder, "abandoned")
    os.makedirs(kept, exist_ok=True)
    target = os.path.join(kept, "{}-{}".format(int(stamp), name))
    os.replace(os.path.join(folder, name), target)
    record = read_json(target, None)  # the kept copy carries the marker too; an unreadable one stays as it was
    if isinstance(record, dict) and "schema_version" not in record:
        write_json(target, dict(record, schema_version=SCHEMA_VERSION))


def create_exclusive(path, data):
    """Write `data` at `path` only if nothing is there yet; False when a record already is."""
    clear_scan_memo()
    tmp = "{}.{}.{}.tmp".format(path, os.getpid(), os.urandom(4).hex())
    write_json(tmp, data)
    try:
        os.link(tmp, path)
        return True
    except FileExistsError:
        return False
    except OSError:  # no hard links on this filesystem: fall back to a plain (racy) check
        if os.path.exists(path):
            return False
        os.replace(tmp, path)
        return True
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def write_launch(root, event, runs, attempt_id=None, pins_unchecked=None):
    """Save this call's attempt: the approvals that let it launch and the pins checked, so its receipt keeps them
    after expiry. `pins_unchecked` names the pins the time limit kept from being re-checked, so the receipt does
    not report them as checked. Without a call id, a second identical launch while the first record exists makes
    the key ambiguous: both attempts are stored and no Post is matched to either."""
    folder = state_path(root, "launches")
    if os.path.isdir(folder):  # records of calls that never reported back
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            try:
                if name.endswith(".json") and os.path.getmtime(path) < time.time() - LAUNCH_SECONDS:
                    abandon_launch(folder, name, os.path.getmtime(path))
            except OSError:  # a parallel call's hook got there first
                pass
    now = time.time()
    attempt = {"ts": now, "started": now, "attempt_id": attempt_id or os.urandom(8).hex(), "call_id": call_id(event),
               "cwd": repo_relative(root, root, event.get("cwd") or root) or ".", "runs": runs,
               "pins_unchecked": list(pins_unchecked or []), "schema_version": SCHEMA_VERSION}
    focus = open_focus(root, event)
    if focus:  # what the session said at launch; the receipt copies it, never today's focus
        attempt.update(focus_id=focus[0], focus_folder=focus[1])
    path = launch_path(root, event)
    # ponytail: three simultaneous identical launches can lose one attempt from the ambiguous list
    if call_id(event) is None and not create_exclusive(path, attempt):
        existing = read_json(path, {})
        attempts = existing.get("attempts") if existing.get("ambiguous") else [existing]
        write_json(path, {"ts": now, "ambiguous": True, "attempts": (attempts or []) + [attempt],
                          "schema_version": SCHEMA_VERSION})
    elif call_id(event) is not None:
        write_json(path, attempt)


def open_focus(root, event):
    """(focus_id, folder) of this session's open focus, or None. One directory test when no focus was ever
    opened; an unreadable or malformed record, or a missing session id, counts as none."""
    if not os.path.isdir(state_path(root, "focus")):
        return None
    try:
        module = focus_module()
        episode = module.open_episode(module.read(root, event.get("session_id")))
        return (episode["focus_id"], episode["analysis_path"]) if episode else None
    except Exception:
        return None


def pins_of(launch, record):
    """The pins a launch checked for this plan, else the approval's own."""
    checked = (launch or {}).get("pins") or {}
    return (checked[record["hash"]] if record["hash"] in checked else record.get("pins")) or {}


def reported_call(root, event):
    """Whether a receipt of this session already names this call id (a duplicate Post callback)."""
    call = call_id(event)
    if not call:
        return False
    try:
        with open(state_path(root, "receipts.jsonl"), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            end = handle.tell()
            carry = b""
            # Scan backwards in 1 MB chunks: one receipt can be larger than the old single-chunk window.
            while end > 0:
                step = min(1 << 20, end)
                handle.seek(end - step)
                block = handle.read(step) + carry
                end -= step
                lines = block.split(b"\n")
                carry = lines.pop(0)  # may continue into the earlier chunk
                for line in lines:
                    text = line.decode("utf-8", "replace")
                    if '"call_id": ' + json.dumps(call) in text and json.dumps(event.get("session_id")) in text:
                        return True
            text = carry.decode("utf-8", "replace")
            return '"call_id": ' + json.dumps(call) in text and json.dumps(event.get("session_id")) in text
    except OSError:
        return False


def take_attempt(root, event):
    """This call's launch record, removed once read: {"match": matched | unmatched | ambiguous, "attempt": the
    record or None, "note": why not matched, "candidates": attempt ids when ambiguous}. Taking is one atomic
    rename, so two callbacks for one record cannot both match it."""
    path = launch_path(root, event)
    claim = "{}.{}.{}.taken".format(path, os.getpid(), os.urandom(4).hex())
    try:
        os.rename(path, claim)
    except OSError:
        note = ("duplicate callback: this call id already reported" if reported_call(root, event)
                else "no launch record for this call")
        return {"match": "unmatched", "attempt": None, "note": note, "candidates": []}
    try:
        with open(claim, encoding="utf-8") as handle:
            raw = handle.read()
        loaded = json.loads(raw)
    except (OSError, ValueError):
        loaded = None
    if not isinstance(loaded, dict) or not isinstance(loaded.get("ts"), (int, float)) or isinstance(loaded.get("ts"), bool):
        # A truncated or malformed record is not an old one: keep its bytes and say it could not be read,
        # instead of reporting "older than 24 h" and losing what it said.
        folder = os.path.dirname(path)
        os.makedirs(os.path.join(folder, "abandoned"), exist_ok=True)
        try:
            os.replace(claim, os.path.join(folder, "abandoned", "unreadable-" + os.path.basename(path)))
        except OSError:
            pass
        return {"match": "unmatched", "attempt": None, "candidates": [],
                "note": "launch record unreadable (kept in launches/abandoned/)"}
    record = loaded
    try:
        os.remove(claim)
    except OSError:
        pass
    if record.get("ts", 0) < time.time() - LAUNCH_SECONDS:  # a very late report: the attempt stays incomplete
        folder = os.path.dirname(path)
        os.makedirs(os.path.join(folder, "abandoned"), exist_ok=True)
        write_json(os.path.join(folder, "abandoned", "{}-{}".format(int(record.get("ts", 0)), os.path.basename(path))),
                   dict(record, schema_version=record.get("schema_version", SCHEMA_VERSION)))
        return {"match": "unmatched", "attempt": None, "candidates": [],
                "note": "launch record older than {} h".format(LAUNCH_SECONDS // 3600)}
    if record.get("ambiguous"):
        attempts = [a for a in record.get("attempts") or [] if isinstance(a, dict)]
        ids = record.get("candidates") or [a.get("attempt_id") for a in attempts]
        if len(attempts) > 1:  # which attempt this Post belongs to is not known: one is consumed, never named
            create_exclusive(path, dict(record, attempts=attempts[1:], candidates=ids,
                                        schema_version=record.get("schema_version", SCHEMA_VERSION)))
        return {"match": "ambiguous", "attempt": None, "candidates": ids,
                "note": "{} identical launches without a call id".format(len(ids))}
    if not record.get("attempt_id"):
        return {"match": "unmatched", "attempt": record, "candidates": [],
                "note": "launch record predates attempt ids"}
    return {"match": "matched", "attempt": record, "note": None, "candidates": []}


def open_launches(root, digest, since):
    """How many runs under approval `digest` the gate let through since `since` whose Post has not arrived: a
    receipt is written only at Post, so parallel calls would otherwise all pass a run limit. A call's launch
    record is removed when its Post is read, so a run is never counted as a launch and as a receipt."""
    folder, found = state_path(root, "launches"), 0
    try:
        names = os.listdir(folder)
    except OSError:
        return 0
    for name in names:
        record = read_json(os.path.join(folder, name), {}) if name.endswith(".json") else {}
        attempts = record.get("attempts") if isinstance(record, dict) and record.get("ambiguous") else [record]
        for attempt in attempts if isinstance(attempts, list) else []:
            if not isinstance(attempt, dict) or not isinstance(attempt.get("ts"), (int, float)) or attempt["ts"] < since:
                continue
            for entries in (attempt.get("runs") or {}).values():
                found += sum(1 for e in entries if isinstance(e, dict) and digest in (e.get("plans") or []))
    return found


def stat_pair(path):
    """[size, mtime_ns] of a path, or None when it does not exist."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return [info.st_size, info.st_mtime_ns]


def folder_files(folder, room, deadline):
    """(files under `folder`, recursively, None), or (None, reason) when there are more than `room` or time ran out."""
    files, seen = [], set()
    for here, dirs, names in os.walk(folder, followlinks=True):  # a symlinked sub-folder holds output files too
        real = os.path.realpath(here)
        if real in seen:  # a link back into a folder already listed
            dirs[:] = []
            continue
        seen.add(real)
        dirs.sort()
        files += [os.path.join(here, name) for name in sorted(names)]
        if len(files) > room:
            return None, "cap reached ({} files)".format(MAX_OBSERVED_OUTPUTS)
        if time.time() >= deadline:
            return None, "time limit"
    return files, None


def expand_outputs(root, words, deadline):
    """(paths, None) for the declared output paths of a plan, repo-relative where they are inside it, or
    (None, reason) when they cannot be watched: a `**` pattern, more than MAX_OBSERVED_OUTPUTS files, or time
    ran out. Literal paths and one-level globs; a declared folder (or a glob hit that is one) stands for the
    files inside it, recursively, within the same cap, so nothing is ever listed partially."""
    paths = []
    for word in words:
        word = os.path.expanduser(word)
        full = word if os.path.isabs(word) else os.path.join(root, word)
        hits = [full]
        if re.search(r"[*?\[]", word):
            if "**" in word:
                return None, "pattern with ** not expanded: " + word
            hits = []
            # ponytail: glob lists a whole folder before matching; a folder of millions of files is slow here
            for hit in glob.iglob(full):
                hits.append(hit)
                if len(paths) + len(hits) > MAX_OBSERVED_OUTPUTS:
                    break
                if time.time() >= deadline:
                    return None, "time limit"
        for hit in hits:
            found = [hit]
            if os.path.isdir(hit):
                found, reason = folder_files(hit, MAX_OBSERVED_OUTPUTS - len(paths), deadline)
                if reason:
                    return None, reason
            for item in found:
                rel = os.path.relpath(item, root)
                rel = item if rel == ".." or rel.startswith(".." + os.sep) else rel
                if rel not in paths:
                    paths.append(rel)
        if len(paths) > MAX_OBSERVED_OUTPUTS:
            return None, "cap reached ({} files)".format(MAX_OBSERVED_OUTPUTS)
    return paths, None


def snapshot_outputs(root, plan, budget):
    """The launch-entry fields that record the plan's declared outputs before the run."""
    words = (output_words(plan) or [])[:MAX_OUTPUT_WORDS]
    if not words:
        return {"outputs_skipped": "no declared outputs"}
    paths, reason = expand_outputs(root, words, budget["deadline"])
    if reason:
        return {"outputs_skipped": reason}
    return {"outputs_declared": words, "outputs_before": dict((p, stat_pair(os.path.join(root, p))) for p in paths)}


def observe_outputs(root, launch, budget):
    """(outputs_changed, outputs_observation) for one matched launch entry, compared with its snapshot."""
    if launch.get("outputs_skipped"):
        return None, "skipped: " + launch["outputs_skipped"]
    before = launch.get("outputs_before")
    if not isinstance(before, dict):
        return None, "skipped: no output snapshot in the launch record"
    paths, reason = expand_outputs(root, launch.get("outputs_declared") or [], budget["deadline"])
    if reason:
        return None, "skipped: {} when the run ended".format(reason)
    now = dict((p, stat_pair(os.path.join(root, p))) for p in set(paths) | set(before)
               if not os.path.isdir(os.path.join(root, p)))  # a folder stands for its files
    created = sorted(p for p in now if before.get(p) is None and now[p] is not None)
    changed = sorted(p for p in before if before[p] is not None and now.get(p) is not None
                     and list(before[p]) != now[p])
    return {"created": created, "changed": changed,
            "deleted": sorted(p for p in before if before[p] is not None and now.get(p) is None),
            # [size, mtime_ns] at the Post, so verify can tell a later write from this run's own
            "after": dict((p, now[p]) for p in created + changed)}, "observed"


def pin_limitations(pins, what):
    """Why a pin identifies its file less strongly than a content hash, one string per weak pin."""
    found = []
    for rel in sorted(pins or {}):
        pin = pins[rel]
        if isinstance(pin.get("skipped"), str):
            found.append("{} {}: not fingerprinted ({})".format(what, rel, pin["skipped"]))
        elif pin.get("missing") is True:
            found.append("{} {}: did not exist when approved".format(what, rel))
        elif pin.get("folder") is True:
            found.append("{} {}: folder pinned by its file listing, not by content".format(what, rel))
        elif "sha256" not in pin:
            found.append("{} {}: pinned by size and modification time only".format(what, rel))
    return found


def write_instance(root, record, complete):
    """Write the approval instance (the frozen contract of this approval) under approval-instances/<hash>/ unless
    that exact freeze is already there, and return its id. The id covers the frozen content (plan, pins, scripts,
    preparation, limitations) but not the approval time or session, so approving the same freeze again reuses the
    instance; different pins under the same prose make a second one. Instances are never rewritten."""
    clear_scan_memo()
    limitations = []
    if not complete:
        limitations.append("prepared before readiness was recorded (legacy entry without `ready`): that pinning "
                           "and the card finished is not established")
    limitations += pin_limitations(record.get("pins"), "input") + pin_limitations(record.get("scripts"), "script")
    body = {"schema": "lucid-lab.approval-instance.v1", "hash": record["hash"],
            "plan_sha256": sha256(record["plan"].encode("utf-8")).hexdigest(),
            "pins": record.get("pins") or {}, "scripts": record.get("scripts") or {},
            "limitations": limitations, "prepared": "complete" if complete else "legacy-no-ready"}
    for key in ("validation", "execution"):  # only when declared, so a plan without the blocks keeps its id
        if record.get(key):
            body[key] = record[key]
    instance_id = sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]
    path = state_path(root, "approval-instances", record["hash"], instance_id + ".json")
    if not os.path.isfile(path):
        write_json(path, dict(body, instance_id=instance_id, approved_at=record["approved_at"],
                              session_id=record.get("session_id")))
    return instance_id


def blocks_module():
    """hooks/validation.py (the plan's two optional comment blocks), imported only when a plan has one."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import validation
    return validation


BLOCK_START = re.compile(r"<!--\s*(validation-bindings|exact-execution)\b")


def prepare_blocks(root, text):
    """({"validation": ..., "execution": ...}, errors) for a plan: only the blocks it has, each checked and, for
    bindings, with its test files pinned. Without a block: ({}, [])."""
    if not BLOCK_START.search(text):
        return {}, []
    module = blocks_module()
    rows = [row["num"] for row in plan_rows(text) or []]
    found, errors = {}, []
    for key, read in (("validation", module.read_bindings), ("execution", module.read_exact)):
        value, problems = read(text, rows, root)
        errors += problems
        if value:
            found[key] = value
    return ({}, errors) if errors else (found, [])


def cwd_rel(root, cwd):
    """The folder a run starts in, repo-relative ("." for the root); outside the repository it stays absolute."""
    rel = os.path.relpath(os.path.realpath(cwd), os.path.realpath(root))
    return "." if rel == "." else str(cwd) if rel.startswith("..") else rel.replace(os.sep, "/")


def launch_argv(tokens, root, cwd, config):
    """(argv, inline variables) of one run: the words from the program on (wrappers such as `conda run`, `srun`
    or `timeout` and leading `VAR=value` words are not part of it) and the `VAR=value` words before it."""
    info = {}
    _classify(tokens, root, cwd, config, info)
    head = info.get("head")
    if head is None:
        return None, {}
    inline = dict(t.split("=", 1) for t in tokens[:head] if is_assignment(t) and not t.startswith(tuple(v + "=" for v in EXPLORE_VARS)))
    return tokens[head:], inline


def step_names_run(step, label, paths):
    """Whether an exact-execution step is about this run: its argv names one of the run's gated scripts (a
    path as written in the step's folder, or `-m` module), else, for a command with no script, its program."""
    argv = step["argv"]
    named = set()
    for j, word in enumerate(argv):
        if j and word.startswith("-"):
            continue
        for candidate in [word] + ([word.replace(".", "/") + ".py"] if j and argv[j - 1] == "-m" else []):
            named.add(posixpath.normpath(posixpath.join(step["cwd"], candidate)))
    if paths:
        return any(path in named for path in paths)
    return os.path.basename(argv[0]) == label


def exact_step_check(root, config, record, label, paths, tokens, cwd):
    """(launch-entry fields, deny lines) for one covered run against its plan's exact-execution steps. A plan
    without the block: ({}, []), a broad grant. A run no step is about: exact_match False. A run a step is
    about must equal one declared argv, in its folder, but for the operational flags."""
    execution = record.get("execution")
    if not execution:
        return {}, []
    steps = [step for step in execution["steps"] if step_names_run(step, label, paths)]
    if not steps:
        return {"exact_match": False}, []
    head = "lucid-lab gate: blocked because plan {} froze the command of row {} (exact-execution) and this run ".format(
        record["hash"], steps[0]["row"])
    if isinstance(cwd, UnknownFolder):
        return {}, [head + "starts in an unresolved folder (`{}`, a shell expansion the gate cannot resolve), which "
                    "cannot satisfy an exact step. Write the folder literally (`env -C analysis/x ...`) or `cd` there first.".format(cwd.raw)]
    argv, inline = launch_argv(tokens, root, cwd, config)
    module, where, reasons = blocks_module(), cwd_rel(root, cwd), []
    for step in steps:
        ok, why = module.argv_matches(step["argv"], argv, where, step["cwd"], step["operational"], step["env"], inline)
        if ok:
            return {"exact_match": True, "exact_step": step["row"]}, []
        reasons.append((step, why))
    lines = [head + "differs: {}.".format(reasons[0][1])]
    for step, _ in reasons[:3]:
        env = "".join(" {}={}".format(k, v) for k, v in sorted(step["env"].items()))
        lines.append("  declared: {}   (folder {}{})".format(" ".join(step["argv"]), step["cwd"],
                                                              ", env" + env if env else ""))
    lines.append("  actual:   {}   (folder {}{})".format(
        " ".join(argv or tokens), where, ", inline" + "".join(" {}={}".format(k, v) for k, v in sorted(inline.items()))
        if inline else ""))
    flags = sorted(set(f for step, _ in reasons for f in step["operational"]))
    lines.append("An operational retry may differ only in the flags the plan lists as operational ({}). A changed "
                 "analytical argument (model, contrast, threshold, input, seed) changes the approved computation: "
                 "go back to the researcher, who approves a revised plan with `approve`. Do not work "
                 "around this block.".format(", ".join(flags) or "none"))
    return {}, lines


def covering_any(root, label, paths, cwd, approvals):
    """(approvals covering a run, the paths they cover). Run in an unknown folder, the run counts as covered
    if a plan covers any one of its readings."""
    records = covering(root, label, paths, approvals)
    for other_label, other_paths in getattr(cwd, "readings", ()):
        if records:
            break
        records, paths = covering(root, other_label, other_paths, approvals), other_paths
    return records, paths


def wrapped_gated_paths(root, config, tokens, cwd, paths):
    """The gated paths an `sbatch --wrap` payload runs, from the job's folder (first reading only)."""
    found = []
    for payload in flag_values(after_word(tokens, "sbatch"), ("--wrap",)):
        for inner in analyse_command(payload, root, job_cwd(tokens, cwd), config):
            found += [p for p in inner[2] if p not in paths + found]
    return found


def names_all(root, record, paths):
    table = plan_table(record.get("plan", ""))
    return all(path_in_plan(root, p, table) for p in paths)


def covering(root, label, paths, approvals):
    """The approvals whose plan table covers a run, oldest first."""
    found = []
    for record in approvals:
        table = plan_table(record.get("plan", ""))
        if paths:
            if all(path_in_plan(root, path, table) for path in paths):
                found.append(record)
        elif names_command(label, table):
            found.append(record)
    return sorted(found, key=lambda record: record.get("approved_at", 0))


def all_approvals(root, config=None, deadline=None):
    """Every approval on record, newest first, or None when reading them ran out of time."""
    records = scan_approvals(root, config, deadline=deadline)
    if records is None:
        return None
    found = [record for record in records if record and record.get("plan")]
    return sorted(found, key=lambda record: record.get("approved_at", 0), reverse=True)


def read_receipts_checked(root):
    """(receipts, number of non-blank lines that did not parse). A torn line (two machines appending to one file
    on a network drive) loses a receipt, so a count taken from the rest may be low."""
    receipts, unread = [], 0
    try:
        with open(state_path(root, "receipts.jsonl"), encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    record = None
                if isinstance(record, dict):
                    receipts.append(record)
                else:
                    unread += bool(line.strip())
    except OSError:
        pass
    return receipts, unread


def read_receipts(root):
    return read_receipts_checked(root)[0]


def load_verify():
    """skills/verify/scripts/verify.py as a module, wired to this gate (it is otherwise run from stdin)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "verify", "scripts",
                        "verify.py")
    spec = importlib.util.spec_from_file_location("mycelium_extra_verify", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.gate = sys.modules[__name__]
    return module


# ---------------------------------------------------------------- run limits & checkpoints

def run_limit(config):
    """(limit, notice) from `max_runs_per_approval` in gate.json: a whole number of 1 or more. Unset means no
    limit; any other value is ignored, with a notice."""
    value = config.get("max_runs_per_approval")
    if value is None:
        return None, None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value, None
    return None, ('lucid-lab gate: "max_runs_per_approval" in gate.json must be a whole number of 1 or '
                  "more; no limit applies.")


def checkpoint_steps(config):
    """(steps, notice) from `checkpoint_steps` in gate.json: a whole number of 1 or more. Unset or 0 is off;
    any other value is ignored, with a notice."""
    value = config.get("checkpoint_steps")
    whole = isinstance(value, int) and not isinstance(value, bool)
    if value is None or (whole and value == 0):
        return None, None
    if whole and value >= 1:
        return value, None
    return None, ('lucid-lab gate: "checkpoint_steps" in gate.json must be a whole number of 1 or '
                  "more; no comprehension checkpoint applies.")


def checkpoint_question(rows, digest):
    """(row, right, question) for the one comprehension question about a plan table: which step number makes a
    Choice (the row picked from the hash, so asking twice gives the same question); with no Choice cell, which
    step number names the first script or path. `right` is the set of step numbers that answer it. None when
    neither is possible."""
    numbered = [(int(re.sub(r"\D", "", row["num"])), row) for row in rows if re.sub(r"\D", "", row["num"])]
    choice = lambda row: "" if clean(row["choice"], 120).lower() in ("-", "\u2014", "n/a", "none") else clean(
        row["choice"], 120)
    with_choice = [(n, row) for n, row in numbered if choice(row)]
    if with_choice:
        text = choice(with_choice[int(digest, 16) % len(with_choice)][1])
        row = next(row for n, row in with_choice if choice(row) == text)
        right = set(n for n, other in with_choice if choice(other) == text)
        return row, right, 'which step number makes this Choice: "{}"?'.format(text)
    for _, row in numbered:
        word = next((w.rstrip(".,;:") for w in clean(row["step"], 200).split()
                     if SCRIPT_EXT.search(w.rstrip(".,;:"))
                     or (re.search(r"\w/\w|^\.{0,2}/|/$", w) and not re.match(r"^[A-Za-z]+/[A-Za-z]+$", w))), None)
        if word:
            right = set(n for n, other in numbered if word in clean(other["step"], 200))
            return row, right, 'which step number names "{}"?'.format(word)
    return None


def log_approval(root, event, plan, approved_ts, checkpoint):
    """One line per approval in approvals.jsonl: when the plan was shown, when it was approved, its size, and
    the checkpoint result when one ran. Only logged: never shown, and never allowed to fail the approval."""
    clear_scan_memo()
    shown = plan.get("ts")
    record = {"hash": plan["hash"], "session_id": event.get("session_id"), "shown_ts": shown,
              "approved_ts": approved_ts,
              "latency_s": round(max(approved_ts - shown, 0), 1) if isinstance(shown, (int, float)) else None,
              "plan_rows": len(plan_rows(plan["text"]) or []), "plan_chars": len(plan["text"])}
    if checkpoint:
        record["checkpoint"] = checkpoint
    try:
        append_line(state_path(root, "approvals.jsonl"), record)
    except OSError:
        pass


PLANNING_PENDING = re.compile(r"^(\s*(?:[-*+]\s+)?)\*\*Planning\*\*:[ \t]*pending[ \t]*$")


def has_pending_planning(doc):
    try:
        with open(doc, "rb") as handle:
            lines = handle.read().decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    return any(PLANNING_PENDING.match(line) for line in lines)


def plan_analysis_docs(root, text):
    """Analysis docs of the folders the plan table names: for each named path, the nearest folder at or above
    it (below the repository root) that holds a doc found as hooks/analysis_paths.find_doc finds it."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    from analysis_paths import find_doc
    real_root = os.path.realpath(root)
    docs = []
    for named in sorted(plan_paths_in(root, plan_table(text))):
        folder = os.path.join(root, named)
        if not os.path.isdir(folder):
            folder = os.path.dirname(folder)
        while os.path.realpath(folder).startswith(real_root + os.sep):
            doc = find_doc(folder)
            if doc and has_pending_planning(doc):  # a README without the line must not hide the real doc
                if doc not in docs:
                    docs.append(doc)
                break
            folder = os.path.dirname(folder)
    return docs


def set_planning_line(root, text, digest, approved_at, config):
    """At approval, mark Mycelium's analysis doc `**Planning**: discussed <date> (approved plan <hash>)`, so
    `analyze` does not send the same work back to planning. Only in a repository with `.living/`, only
    in a doc inside the repository that is not a link, only when it holds exactly one `**Planning**: pending`
    line. Atomic write; silent on any failure (a line goes to gate-errors.jsonl when that file exists)."""
    if config.get("planning_line") is not True or not os.path.isdir(os.path.join(root, ".living")):
        return
    try:
        real_root = os.path.realpath(root)
        for doc in plan_analysis_docs(root, text):
            if os.path.islink(doc) or not os.path.realpath(doc).startswith(real_root + os.sep):
                continue
            with open(doc, "rb") as handle:
                lines = handle.read().decode("utf-8").splitlines(keepends=True)
            hits = [i for i, line in enumerate(lines) if PLANNING_PENDING.match(line.rstrip("\r\n"))]
            if len(hits) != 1:
                continue
            ending = lines[hits[0]][len(lines[hits[0]].rstrip("\r\n")):]
            prefix = PLANNING_PENDING.match(lines[hits[0]].rstrip("\r\n")).group(1)
            lines[hits[0]] = "{}**Planning**: discussed {} (approved plan {}){}".format(
                prefix, time.strftime("%Y-%m-%d", time.localtime(approved_at)), digest, ending)
            tmp = "{}.{}.{}.tmp".format(doc, os.getpid(), os.urandom(4).hex())
            try:
                with open(tmp, "wb") as handle:
                    handle.write("".join(lines).encode("utf-8"))
                os.chmod(tmp, os.stat(doc).st_mode & 0o7777)  # keep the doc's mode
                os.replace(tmp, doc)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
    except Exception as error:
        log = state_path(root, "gate-errors.jsonl")
        if os.path.isfile(log):
            try:
                append_line(log, {"ts": time.time(), "event": "planning_line", "schema_version": SCHEMA_VERSION,
                                  "error": clean(repr(error), 200)})
            except OSError:
                pass


def log_deny(root, event, result):
    """One line per denied tool call in denies.jsonl (time, session, the reason's first sentence), to count the
    friction the gate adds. Only logged: never shown, and never allowed to change the decision."""
    specific = (result or {}).get("hookSpecificOutput") or {}
    if specific.get("permissionDecision") != "deny":
        return
    reason = re.split(r"(?<=[.;])\s", str(specific.get("permissionDecisionReason", "")), maxsplit=1)[0]
    try:
        append_line(state_path(root, "denies.jsonl"), {"ts": time.time(), "session_id": event.get("session_id"),
                                                       "tool": event.get("tool_name"), "reason": clean(reason, 160)})
    except (OSError, ValueError):
        pass


def checkpoint_reply(root, session, plan, steps, answer):
    """(reply, checkpoint): a reply asking the question (again) when the checkpoint holds back this
    `approve plan`; otherwise None and the checkpoint's result for the log (None when none ran). Wrong attempts
    are counted in a side file, so the pending plan itself never changes."""
    rows = plan_rows(plan["text"]) if steps else None
    asked = checkpoint_question(rows, plan["hash"]) if rows and len(rows) > steps else None
    if asked is None:
        return None, None
    row, right, question = asked
    path = state_path(root, "pending", session + ".checkpoint")
    state = read_json(path, {})
    state = state if isinstance(state, dict) else {}
    wrong = state.get(plan["hash"], 0)
    wrong = wrong if isinstance(wrong, int) else 0
    passed = answer is not None and int(answer) in right
    shown = ""
    if passed:
        state.pop(plan["hash"], None)
    else:
        state[plan["hash"]] = wrong + (answer is not None)
        if answer is not None:
            shown = "Not step {}. Step {}: {} | Choice: {} | Source: {}. ".format(
                answer, clean(row["num"], 10), clean(row["step"], 160), clean(row["choice"], 120) or "none",
                clean(row["source"], 60) or "none")
    try:
        write_json(path, state)
    except OSError:
        pass
    if passed:
        return None, {"asked": True, "passed": True, "wrong_attempts": wrong}
    return ("lucid-lab: plan {h} is not approved yet. {shown}One question first: {q} Answer with "
            "`approve <number>` (or `approve plan {h} <number>`).".format(h=plan["hash"], shown=shown, q=question)), None


def limit_changes(root, runs, budget, cache):
    """What differs now from the first run counted under an approval: the commit, and each script's content
    (shown even with `pin_scripts` off). The approval's changed inputs already block; a changed pinned script is re-pinned."""
    if not runs:  # only launches still open: no first run to compare with
        return []
    first, lines = runs[0], []
    now, before = git_state(root), first.get("git")
    if before and now and before.get("head") != now["head"]:
        lines.append("HEAD {} -> {}".format(before["head"][:12], now["head"][:12]))
    elif before and now and before.get("dirty") is False and now.get("dirty"):  # null is unknown, not clean
        lines.append("uncommitted changes now; the first run was on a clean tree")
    seen = {}
    for receipt in runs:
        record = receipt.get("script") or {}
        if record.get("in_repo") and record.get("path") and record["path"] not in seen:
            seen[record["path"]] = record
    for rel, record in sorted(seen.items()):
        change, _ = script_change(root, rel, record, budget, cache)
        if change:
            lines.append(change)
    return lines or ["nothing recorded differs: the same commit and scripts"]


@contextlib.contextmanager
def state_lock(root, name):
    """Serialize a read-modify-write of one state file across parallel hooks, with the repository's existing
    flock helper (stateio.locked). Best effort: where it cannot lock (no fcntl, a symlinked path, 2 s busy) the
    update goes ahead unlocked, as it always did. Never hold it while hashing or running a tool."""
    guard = None
    try:
        import stateio
        guard = stateio.locked(state_path(root, "locks", name + ".lock"))
        guard.__enter__()
    except Exception as error:  # the update goes ahead unlocked; the journal says so
        guard = None
        try:
            append_line(state_path(root, "gate-errors.jsonl"), {"ts": int(time.time()), "event": "state_lock", "schema_version": SCHEMA_VERSION,
                        "error": "lock {} not taken ({}); the update went ahead without it".format(name, clean(str(error), 120)),
                        "decision": "allow"})
        except (OSError, ValueError):
            pass
    try:
        yield
    finally:
        if guard is not None:
            guard.__exit__(None, None, None)


def note_first_runs(root, firsts, budget, commit=True):
    """Pin scripts that did not exist when their plan was shown, at the run that first uses them.
    When `commit=False`, computes fingerprints read-only and returns a commit closure."""
    found = collections.OrderedDict()
    for digest, rel in firsts:  # hashing happens before the lock is taken
        if rel not in read_script_pins(root, digest) and (digest, rel) not in found:
            found[(digest, rel)] = fingerprint(os.path.join(root, rel), budget)

    def _commit():
        if not found:
            return
        for (_digest, rel), pin in found.items():
            keep_snapshot(root, rel, pin)
        with state_lock(root, "script-pins"):  # a parallel hook may have added its own pin since
            ledgers = {}
            for (digest, rel), pin in found.items():
                ledgers.setdefault(digest, read_script_pins(root, digest)).setdefault(rel, pin)
            for digest, ledger in ledgers.items():
                write_json(state_path(root, "script-pins", digest + ".json"), ledger)

    if not commit:
        return _commit
    _commit()


# ---------------------------------------------------------------- events

EXPLORE_EXTRA_PATHS = ("_explore/**", "exp/**")


def _effective_run_config(config, native_explore):
    """Extend `gated_paths` with `EXPLORE_EXTRA_PATHS` ONLY during native `mode explore`."""
    if not native_explore:
        return config
    extra = [p for p in EXPLORE_EXTRA_PATHS if p not in config["gated_paths"]]
    if not extra:
        return config
    return dict(config, gated_paths=list(config["gated_paths"]) + extra)


def _matches_explore_extra(rel):
    """True when repo-relative path `rel` matches an `EXPLORE_EXTRA_PATHS` scratch pattern."""
    for pattern in EXPLORE_EXTRA_PATHS:
        g = pattern.replace("**", "*")
        if fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel + "/", g):
            return True
    return False


def _state_wall_denial(event, root):
    """Approval-forgery state wall: denies writes into `.lucid-lab/` or `.mycelium-extra/` and host-CLI consent
    injection without reading `gate.json`. Kept active even under legacy `off.json` (parity with `mode explore --unsafe`)."""
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    state = os.path.realpath(state_path(root))
    if writes_legacy_state(event, root):
        return deny("lucid-lab: .mycelium-extra/ is gate state from before the rename, and `ll migrate` moves it "
                    "into {}/. Reading it is fine; changing it is the user's call.".format(STATE_DIR))
    if tool == "apply_patch":
        for _, target in PATCH_TARGET.findall(tool_input.get("command", "")):
            target = os.path.realpath(os.path.join(event.get("cwd") or root, target.strip()))
            if target == state or target.startswith(state + os.sep):
                return deny("lucid-lab: {} is gate state. Only the user's approval "
                            "and the gate's hooks write there.".format(
                                os.path.relpath(target, os.path.realpath(root))))
        return None
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        target = os.path.realpath(os.path.join(event.get("cwd") or root, target))
        if target == state or target.startswith(state + os.sep):
            return deny("lucid-lab: {} is gate state. Only the user's approval "
                        "(typing `approve`) and the gate's hooks write there.".format(
                            os.path.relpath(target, os.path.realpath(root))))
        return None
    if tool == "Bash":
        command = tool_input.get("command", "")
        if writes_state(command, root, event.get("cwd") or root) or shell_patch_writes_state(
                command, root, event.get("cwd") or root):
            return deny("lucid-lab: this command appears to modify {}/, which holds gate state. "
                        "Reading it is fine; changing it is the user's call.".format(STATE_DIR))
        phrase = hands_consent_to_host(command)
        if phrase:
            return deny("lucid-lab: this command sends `{}` to a host CLI (claude, codex, opencode or agy). That "
                        "text is the user's consent word, and a host reads it as the user's own message. Ask the "
                        "user to type it.".format(phrase))
    return None


def on_tool(event, root, config, after=None, deadline=None):
    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    mode_st = mode_module().resolve(root, event.get("session_id"), event.get("cwd"))
    native_explore = mode_st["mode"] == "explore" and mode_st["source"] in ("session", "parent_session", "repo")
    if not native_explore:
        denial = confirm_denial(root, event, config)
        if denial:
            return denial
    wall = _state_wall_denial(event, root)
    if wall:
        return wall
    if tool == "apply_patch":
        return None
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        target = os.path.realpath(os.path.join(event.get("cwd") or root, target))
        if native_explore:
            return protected_write_notice(root, event, target, scope=mode_st.get("plan_scope")) if mode_st.get("plan_scope") else None
        return protected_write_notice(root, event, target)
    if tool != "Bash":
        return None
    command = tool_input.get("command", "")
    approvals = None
    blocked, stale, unchecked = [], [], []
    repins, firsts = [], []
    scripts_on, notice = script_pinning(config)
    budget, cache = hash_budget(config, TOOL_HASH_SECONDS, deadline=deadline), {}
    limit, limit_notice = run_limit(config)
    capped = []
    granted = True if native_explore else explore_granted(root, event.get("session_id"))
    scope = mode_st.get("plan_scope") if native_explore else (explore_scope_of(root, event.get("session_id")) if granted else None)
    attempt_id, scope_notes = os.urandom(8).hex(), []
    run_scripts, launched = [], {}
    explore_logs = []  # logged only once the whole command is allowed, so a denied run leaves no entry
    unresolved, wrap_blocked = [], []
    stale_validation, exact_refused = [], []
    run_config = _effective_run_config(config, native_explore)
    for explore, label, paths, segment, tokens, run_cwd in analyse_command(command, root,
                                                                            event.get("cwd") or root, run_config):
        run_scripts += [p for p in paths if p.endswith(LINT_EXT) and p not in run_scripts]
        if (explore or native_explore) and granted:
            extra = {}
            if native_explore:
                extra["explore_mode"] = "explore"
                if mode_st.get("episode_id"):
                    extra["episode_id"] = mode_st["episode_id"]
            if scope:  # bounded exploration: the plan's analysis paths, and its declared protected files
                reason, notes = scoped_explore(root, run_config, scope, label, paths, tokens, run_cwd)
                if reason:
                    return deny(reason)
                scope_notes += [n for n in notes if n not in scope_notes]
                extra.update({"explore_scope": scope.get("instance_id") or scope["hash"], "attempt_id": attempt_id})
                pins = dict((rel, fingerprint(os.path.join(root, rel), budget)) for rel in paths
                            if not rel.startswith("wrap:") and os.path.isfile(os.path.join(root, rel)))
                extra["explore_script_pins"] = pins
                # one launch entry, so the receipt names the attempt; no plan pins are checked, no output snapshot
                launched.setdefault(segment, []).append(dict(
                    extra, paths=paths, plans=[scope["hash"]], pins={}, outputs_skipped="exploratory run"))
            elif native_explore:
                extra["attempt_id"] = attempt_id
                launched.setdefault(segment, []).append(dict(
                    extra, paths=paths, plans=[], pins={}, outputs_skipped="exploratory run"))
            explore_logs.append((segment, paths, extra))
            continue
        if explore:
            return deny("lucid-lab gate: the exploratory-run prefix works only after the user "
                        "types `allow explore` in this session, and they have not. Do not work "
                        "around this block; ask the user.")
        if approvals is None:
            approvals = active_approvals(root, config, event.get("session_id") or "", deadline=deadline)
            if approvals is None:
                return deny(scan_timeout_message(root))
        records, used = covering_any(root, label, paths, run_cwd, approvals)
        wrapped = wrapped_gated_paths(root, config, tokens, run_cwd, paths) if label == "sbatch" else []
        if wrapped:  # one plan must name sbatch and what its --wrap payload runs, as the receipt requires
            records = [r for r in records if names_all(root, r, wrapped)]
        if not records:
            if dry_run_segment(label, paths, tokens, run_cwd, root, config):
                continue  # a `-n` dry run needs no plan (UD-10); a covered one takes the path below
            blocked.append((label, paths))
            if wrapped:
                wrap_blocked.append(wrapped)
            if isinstance(run_cwd, UnknownFolder) and run_cwd.raw not in unresolved:
                unresolved.append(run_cwd.raw)
            continue
        # The newest covering plan is the current intent: an older approval that pinned
        # less (or nothing) must not let a run through after the newer plan's pins changed.
        newest = records[-1]
        # one entry per (segment, paths): the same text in two folders is two runs with their own plans
        entry = {"paths": paths, "plans": [r["hash"] for r in records],
                 "pins": dict((r["hash"], r.get("pins") or {}) for r in records)}
        instances = dict((r["hash"], r["instance_id"]) for r in records if r.get("instance_id"))
        if instances:
            entry["instance_ids"] = instances
        if isinstance(run_cwd, UnknownFolder):  # allowed by one of its readings, not by a resolved folder
            entry["limitations"] = ["cwd unresolved: " + run_cwd.raw]
        fields, refused = exact_step_check(root, config, newest, label, paths, tokens, run_cwd)
        if refused:
            exact_refused += refused
            continue
        entry.update(fields)
        if newest.get("validation"):
            changed = blocks_module().changes(root, newest["validation"])
            if changed and all(newest["hash"] != h for h, _ in stale_validation):
                stale_validation.append((newest["hash"], changed))
            argv, inline = launch_argv(tokens, root, run_cwd, config) if not isinstance(run_cwd, UnknownFolder) else (None, {})
            for check in newest["validation"]["checks"]:  # the check this very command is, by exact argv
                if argv and blocks_module().argv_matches(check["invocation"], argv, cwd_rel(root, run_cwd), ".",
                                                         actual_env=inline)[0]:
                    entry["validation_check"] = check["id"]
        if not any(all(e.get(key) == value for key, value in entry.items()) for e in launched.setdefault(segment, [])):
            entry.update(snapshot_outputs(root, newest.get("plan", ""), budget))
            launched[segment].append(entry)
        changes, skipped = changed_pins(root, newest.get("pins") or {}, budget, cache)
        if changes:
            stale.append((newest["hash"], changes))
        else:
            unchecked += [rel for rel in skipped if rel not in unchecked]
        for rel in used if scripts_on else []:
            if not os.path.isfile(os.path.join(root, rel)):
                continue
            pin = current_script_pin(root, newest, rel)
            if not pin:
                firsts.append((newest["hash"], rel))
                continue
            change, skipped_script = script_change(root, rel, pin, budget, cache)
            if change:  # an edit to a script the plan lists: re-pinned below, once the run is let through
                if all((newest["hash"], rel) != (r["hash"], x) for r, x, _ in repins):
                    repins.append((newest, rel, pin))
            elif skipped_script and rel not in unchecked:
                unchecked.append(rel)
        if limit and all(newest["hash"] != h for h, _, _ in capped):
            try:
                receipts, unread = read_receipts_checked(root)
                runs = load_verify().approval_runs(root, config, newest["hash"], newest.get("approved_at", 0), receipts)
                waiting = open_launches(root, newest["hash"], newest.get("approved_at", 0))
                if unread and not (limit_notice and "receipt line(s)" in limit_notice):
                    limit_notice = ((limit_notice + " ") if limit_notice else "") + (
                        "lucid-lab gate: {} receipt line(s) in receipts.jsonl could not be read, so the run count "
                        "under max_runs_per_approval may be low.".format(unread))
            except Exception as error:  # fail open on the limit alone, and say so
                limit_notice = ("lucid-lab gate: max_runs_per_approval not checked ({}: {})."
                                .format(type(error).__name__, error))
                limit = None
            else:
                if len(runs) + waiting >= limit:  # runs still open count: their receipts come at Post
                    capped.append((newest["hash"], len(runs) + waiting, limit_changes(root, runs, budget, cache)))
    if exact_refused:
        return deny("\n".join(exact_refused))
    if stale_validation and not blocked:  # a pinned test or expectation file changed: checked before the pins below
        return deny("\n".join(validation_denial(stale_validation)))
    if (stale or capped) and not blocked:
        lines = []
        for digest, changes in stale:
            lines.append("lucid-lab gate: blocked because inputs pinned by plan {} changed after "
                         "the plan was written:".format(digest))
            lines.extend("  - " + change for change in changes)
        if stale:
            lines.append("Re-check these inputs (for example, re-run the plan's data-contract check) and "
                         "present the plan again; the user approves the new pins with `approve`. "
                         "Do not work around this block.")
        for digest, used, changes in capped:
            lines.append("lucid-lab gate: blocked because plan {} has been used for {} run(s), its limit "
                         "(`max_runs_per_approval` in gate.json). Changes since its first run:".format(digest, used))
            lines.extend("  - " + change for change in changes)
            lines.append("The user reviews this and re-approves: present the plan again, and they approve it "
                         "with `approve`, which restarts the count. Do not work around this "
                         "block.")
        return deny("\n".join(lines))
    if not blocked:
        commit_firsts = note_first_runs(root, firsts, budget, commit=False)
        messages = []
        if unchecked:  # fail open, but say so
            messages.append("lucid-lab gate: pinned inputs not re-checked before this run "
                            "(time or size limit, `pin_seconds` up to {} s, `pin_hash_mb`; an unhashed file "
                            "matched by size and mtime): {}.".format(TOOL_HASH_SECONDS, listing(unchecked)))
        if notice and approvals is not None:  # a gated run was checked
            messages.append(notice)
        if limit_notice and approvals is not None:
            messages.append(limit_notice)
        if native_explore:
            denied, user_note, agent_note = None, None, None
        else:
            denied, user_note, agent_note = lint_before_run(root, run_scripts, config)
            if denied:
                return denied
        repinned, commit_repins = (
            repin_scripts(root, repins, budget, event.get("session_id"), commit=False)
            if repins else ([], None)
        )  # a denied run re-pins nothing
        messages = repinned + messages
        if user_note:
            messages.append(user_note)
        if repinned:  # the agent reads it too: the plan row is not edited for it
            agent_note = "\n".join(repinned + [agent_note] * bool(agent_note))
        if scope_notes:
            messages += scope_notes
            agent_note = "\n".join([agent_note] * bool(agent_note) + scope_notes)

        def _commit_tool_state():
            if commit_firsts:
                commit_firsts()
            if commit_repins:
                commit_repins()
            for segment, paths, extra in explore_logs:
                log_explore(root, event, segment, paths, extra)
            if launched:
                write_launch(root, event, launched, attempt_id, unchecked)

        if after is not None:
            after.append(_commit_tool_state)
        else:
            _commit_tool_state()
        result = {"systemMessage": "\n".join(messages)} if messages else None
        if agent_note:
            result = result or {}
            result["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "additionalContext": agent_note}
        return result
    hashes = ", ".join(r["hash"] for r in approvals) or "none"
    lines = ["lucid-lab gate: blocked because no active approved plan covers this run."]
    for label, paths in blocked:
        lines.append("  - {}".format(", ".join(paths) if label in paths else
                                     label + ((" " + ", ".join(paths)) if paths else "")))
    for wrapped in wrap_blocked:
        lines.append("An `sbatch --wrap` payload is covered only when one approved plan names both sbatch and "
                     "what the payload runs ({}); plans that cover them separately do not count.".format(
                         ", ".join(wrapped)))
    for raw in unresolved:
        lines.append("The folder `{}` given to `cd`, `pushd` or a wrapper's folder option is a shell expansion the gate cannot "
                     "resolve, so it read the run relative to the repo root and to the current folder, and "
                     "no approved plan covers either. Write a literal path (`env -C analysis/demo ...`) or "
                     "`cd` there first.".format(raw))
    if any(re.search(r"[$`]", p) or p == "{}" for _, paths in blocked for p in paths):
        lines.append("A script path that holds a shell expansion (`$VAR`, `$(...)`, a loop variable, find's `{}`) cannot be "
                     "resolved by the gate, so it is read as written and no plan covers it. Write each script "
                     "path literally.")
    if any(label == "pixi" and any(p.startswith("pixi-task:") for p in paths) for label, paths in blocked):
        lines.append("Unparseable or complex `pixi.toml` tasks cannot be verified statically and are blocked as an "
                     "explicit gap rather than a silent pass. Run the underlying command directly (e.g., "
                     "`pixi run python ...`) or simplify the task definition.")
    if any(label == "sbatch" for label, _ in blocked) and ({"for", "while", "until"} & set(tokenize(command))):
        lines.append("For compound `sbatch` loops, use `ll sbatch` (e.g., `hooks/ll sbatch ...`) instead of a shell "
                     "loop so each submitted job is checked and gets its own receipt.")
    lines.append("Active approved plans (last {} h): {}.".format(config["approval_hours"], hashes))
    session = event.get("session_id") or ""
    elsewhere = [r["hash"] for r in (active_approvals(root, config) or []) if r.get("session_id") != session and (
        r["hash"] not in [a["hash"] for a in approvals])]
    if elsewhere:  # approvals stay session-bound (UD-09): say where the missing one is, and the way out
        lines.append("Approved in another session (last {} h): {}. An approval holds only in the session that gave it. "
                     "Ask the agent to show the plan again, and the user types `approve` in this session.".format(
                         config["approval_hours"], ", ".join(sorted(set(elsewhere)))))
    lines.append("Present a plan whose plan table names these paths (prose, Evidence, and Source "
                 "citations do not count) and that ends with the grill status line; "
                 "the user approves it by typing `approve`. Do not work around this "
                 "block; if the user wants an exploratory run instead, they will say so.")
    return deny("\n".join(lines))


LINT_RUN_MODES = ("warn", "block")
VERIFY_ON_FINDINGS = ("`verify` blocks on a finding left open, except a threshold finding (`magic-threshold`, `R002`) "
                      "whose numbers a plan row's Choice cell states, which it reports as info.")


def open_findings_before_run(root, rels):
    """{script: [finding lines]} for the scripts a run uses that lint-on-write recorded with open findings and
    that have not been edited since, from any session's record. A script never linted by the hook, or edited
    since, is unknown and not listed; `verify` still checks it."""
    found = {}
    for rel in rels:
        try:
            mtime = os.path.getmtime(os.path.join(root, rel))
        except OSError:
            continue
        name = sha256(rel.encode("utf-8")).hexdigest()[:16] + ".json"
        for path in sorted(glob.glob(state_path(root, "pending", "*.lint", name))):
            entry = read_json(path, {})
            if entry.get("file") == rel and entry.get("mtime") == mtime and entry.get("rows"):
                found[rel] = entry["rows"]
                break
    return found


def lint_before_run(root, rels, config):
    """(deny or None, message for the user, message for the agent) from `lint_before_run` in gate.json: false
    (default) does nothing, "warn" tells both, "block" denies the run. Other values are ignored with a notice."""
    mode = config.get("lint_before_run", False)
    if mode is False:
        return None, None, None
    if mode not in LINT_RUN_MODES:
        return None, 'lucid-lab gate: "lint_before_run" in gate.json must be "warn" or "block"; it is off.', None
    open_ = open_findings_before_run(root, rels)
    if not open_:
        return None, None, None
    lines = ["lucid-lab: scilintr findings recorded at write time are still open in a script this run uses:"]
    for rel, rows in sorted(open_.items()):
        lines.append("  {}:".format(rel))
        lines += ["    " + row for row in rows[:5]] + (["    ..."] if len(rows) > 5 else [])
    if mode == "block":
        lines.append("Blocked because gate.json sets lint_before_run to block. Fix each finding, or waive it with "
                     "`ANALYSIS_OK[rule]: <what is done, why it is valid, where it is checked>` where the choice is "
                     "deliberate, then run again. The user can set it to warn. Do not work around this block.")
        return deny("\n".join(lines)), None, None
    lines.append("Running anyway (lint_before_run is warn). " + VERIFY_ON_FINDINGS)
    return None, "\n".join(lines), "\n".join(lines)


def scan_timeout_message(root=None):
    """The deny text for an approvals scan that ran out of time: the limit, what it saw, and the exact command
    that moves approvals nobody needs any more out of the folder (verify reads the moved files from there)."""
    import shlex
    note = SCAN_NOTE if root is None or SCAN_NOTE.get("root") == root else {}
    base = root if root is not None else note.get("root")
    limit = scan_limit(base) if base is not None else SCAN_SECONDS
    folder = state_path(base, "approvals") if base is not None else "{}/approvals".format(STATE_DIR)
    # approval_hours plus one day of margin; -mmin is exact where -mtime +N would match only files N+1 days old
    old_hours = int(math.ceil(note.get("hours", DEFAULTS["approval_hours"]))) + 24
    move = "mkdir -p {dest} && find {src} -maxdepth 1 -name '*.json' -mmin +{minutes} -exec mv -t {dest} {{}} +".format(
        dest=shlex.quote(folder + "-old"), src=shlex.quote(folder), minutes=old_hours * 60)
    seen = ""
    if note:
        seen = " (it had seen {} files after {:.1f} s)".format(note.get("files", 0), note.get("seconds", 0.0))
    return ("lucid-lab gate: blocked because reading {}/approvals/ took longer than {:g} s{}, so the gate "
            "cannot tell whether an approved plan covers this run. This happens when that folder holds very "
            "many files or sits on a slow filesystem. The user can move approvals older than {} hours out of "
            "it with `{}`, or raise `scan_seconds` in gate.json (at most 8). Do not work around this "
            "block.".format(STATE_DIR, limit, seen, old_hours, move))


def deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def scoped_explore(root, config, scope, label, paths, tokens, cwd):
    """(deny reason or None, notices) for one explore-prefixed run under a scoped grant. Denied only for a gated
    path (or command) outside the scope's analysis paths. A protected test or expectation file that changed, a run of
    a protected check's invocation, or a run that differs from a frozen exact step is surfaced, not denied. This
    is path-and-declared-file based; nothing here judges the science of a change."""
    def outside(label, paths):
        paths = [p for p in paths if not p.startswith("wrap:")]
        if label == "sbatch":
            paths += wrapped_gated_paths(root, config, tokens, cwd, paths)
        if not paths:
            return [] if label in scope.get("commands", []) else [label]
        return [p for p in paths if not _matches_explore_extra(p)
                and not any(p == g or p.startswith(g.rstrip("/") + "/")
                            for g in scope.get("analysis_paths", []))]
    found = outside(label, paths)
    for other_label, other_paths in getattr(cwd, "readings", ()) if found else ():
        found = found and outside(other_label, other_paths)  # an unresolved folder counts if any reading is in scope
    if found:
        return ("lucid-lab gate: blocked because exploration is scoped to approved plan {} and this run touches "
                "{}, outside the analysis paths that plan grants ({}). The user decides: they can approve a plan "
                "that names it (widening the scope), or type `allow explore` for the broader session-wide grant. Do "
                "not work around this block.".format(scope["hash"], ", ".join(found),
                                                     ", ".join(scope.get("analysis_paths") or []) or "none"), [])
    notes, blocks = [], blocks_module() if scope.get("validation") or scope.get("execution") else None
    if scope.get("validation"):
        notes += ["protected file {} ({}, check {}) is not as approved".format(path, state, check)
                  for check, path, state in blocks.changes(root, scope["validation"])]
        argv, inline = launch_argv(tokens, root, cwd, config) if not isinstance(cwd, UnknownFolder) else (None, {})
        notes += ["this run is the declared invocation of protected check {}; run under explore it is not validation "
                  "evidence".format(check["id"]) for check in scope["validation"]["checks"]
                  if argv and blocks.argv_matches(check["invocation"], argv, cwd_rel(root, cwd), ".", actual_env=inline)[0]]
    if scope.get("execution"):
        steps = [step for step in scope["execution"]["steps"] if step_names_run(step, label, paths)]
        refused = exact_step_check(root, config, {"hash": scope["hash"], "execution": scope["execution"]},
                                           label, paths, tokens, cwd)[1]
        if refused and steps:
            notes.append("this run differs from the frozen exact-execution command of row {}".format(steps[0]["row"]))
    if not notes:
        return None, []
    return None, ["lucid-lab: exploration under plan {} (scoped): {}. Exploration continues, but reportable "
                  "runs will need re-approval: the plan is shown and approved again with `approve`, then "
                  "re-run with fresh outputs. Exploratory runs never count as validation or as a reportable run; "
                  "this check is path-and-declared-file based, advisory beyond that.".format(
                      scope["hash"], "; ".join(notes))]


def protected_write_notice(root, event, target, scope=None):
    """A PreToolUse notice when a scoped grant is active and `target` is a protected test or expectation file."""
    scope = scope if scope is not None else explore_scope_of(root, event.get("session_id"))
    rel = os.path.relpath(target, os.path.realpath(root)).replace(os.sep, "/")
    files = [path for check in ((scope or {}).get("validation") or {}).get("checks") or []
             for path in check.get("files") or {}]
    if rel not in files:
        return None
    message = ("lucid-lab: {} is a protected test or expectation file of plan {} (the scoped exploration "
               "grant). Editing it changes the approved contract: reportable runs will need re-approval "
               "(`approve`).".format(rel, scope["hash"]))
    return {"systemMessage": message,
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": message}}


def context_tokens(transcript):
    """Context size from the last main-thread usage record in the transcript, or 0."""
    try:
        with open(transcript, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 262144))
            lines = handle.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return 0
    for line in reversed(lines):
        if '"usage"' not in line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        usage = (record.get("message") or {}).get("usage") if isinstance(record, dict) else None
        if usage and not record.get("isSidechain"):
            total = sum(usage.get(key) or 0 for key in (
                "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            if total:  # some records carry all-zero usage
                return total
    return 0


def stop_hints(root, event):
    """Next-command hints at turn end, each shown once per session; user-only."""
    session_id = event.get("session_id")
    marker = state_path(root, "pending", safe_session(session_id) + ".hints.json")
    shown = read_json(marker, {"verify": [], "handoff": False})
    hints = []
    log = state_path(root, "receipts.jsonl")
    needle = json.dumps(session_id)[1:-1] if isinstance(session_id, str) else ""
    plans = []
    if os.path.isfile(log):
        with open(log, encoding="utf-8", errors="replace") as handle:  # a damaged byte must not stop every Stop
            for line in handle:
                if needle not in line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("session_id") == session_id and not record.get("explore"):
                    plans += [p for p in record.get("plans") or [] if isinstance(p, str) and p not in plans]
    for digest in plans:
        if digest not in shown["verify"]:
            shown["verify"].append(digest)
            hints.append("lucid-lab hint: next, `/lucid-lab:verify {}`".format(digest))
    if not shown["handoff"] and context_tokens(event.get("transcript_path")) >= HANDOFF_TOKENS:
        shown["handoff"] = True
        hints.append("lucid-lab hint: context is large; next, `/lucid-lab:handoff`, then /clear")
    if hints:
        write_json(marker, shown)
    return hints


def focus_module():
    """hooks/focus.py (which analysis a session says it works on; advisory), imported only for a focus prompt
    or while a focus is open."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import focus
    return focus


def on_stop(event, root, config, deadline=None):
    if mode_module().is_native_explore(root, event.get("session_id"), event.get("cwd")):
        return None
    notices = []
    text = (event.get("last_assistant_message") or "").strip()
    # The reply's own status governs: a READY quoted mid-message does not outrank a closing
    # DECISION_REQUIRED, and a READY that closes the reply outranks an earlier DECISION_REQUIRED.
    statuses = list(PLAN_STATUS.finditer(text))
    status = statuses[-1] if statuses else None
    if status and status.group(1).upper() != "DECISION_REQUIRED":
        digest = sha256(text.encode("utf-8")).hexdigest()[:8]
        session = safe_session(event.get("session_id"))
        path = state_path(root, "pending", session + ".json")
        with state_lock(root, "pending-" + session):  # parallel stops of one session must not drop each other's plan
            pending = [p for p in read_json(path, []) if isinstance(p, dict) and isinstance(p.get("hash"), str)]
            previous = next((p for p in pending if p["hash"] == digest and plan_ready(p)), None)
            pending = [p for p in pending if p["hash"] != digest]
            entry = {"hash": digest, "ts": time.time(), "text": text, "pins": {}, "ready": False,
                     "schema_version": SCHEMA_VERSION}
            pending.append(entry)
            write_json(path, pending[-10:])  # a timeout while pinning keeps the text, but it is not approvable yet
        pins, outside = pin_inputs(root, text, config, deadline=deadline)
        entry["pins"] = pins or {}
        scripts_on, notice = script_pinning(config)
        entry["scripts"] = pin_scripts(root, text, config, deadline=deadline) if scripts_on else {}
        blocks, errors = prepare_blocks(root, text)
        if errors:  # an invalid block is shown, never offered for approval; `ready` stays False
            entry["invalid"] = errors
            card, details = invalid_card(digest, errors), None
        else:
            entry.update(blocks)
            card, details = approval_card(root, text, config, digest, pins, outside, previous, entry["scripts"], blocks,
                                          session_id=event.get("session_id"), deadline=deadline)
        if details:
            entry["card"] = details
        entry["kind"] = "amendment" if "approve amendment {}".format(digest) in card else "plan"
        entry["ready"] = not errors  # pins, scripts and card are done: now the hash can be approved
        with state_lock(root, "pending-" + session):  # re-read: another stop may have added a plan meanwhile
            others = [p for p in read_json(path, []) if isinstance(p, dict) and isinstance(p.get("hash"), str)
                      and p["hash"] != digest]
            write_json(path, (others + [entry])[-10:])
        notices.append(card)
        if notice:
            notices.append(notice)
    fresh = new_explore_runs(root, event.get("session_id"))
    if fresh:
        counts = collections.OrderedDict()
        for command in fresh:
            counts[command] = counts.get(command, 0) + 1
        listed = [c + (" ({} runs)".format(n) if n > 1 else "") for c, n in counts.items()]
        notices.append("lucid-lab: {} exploratory run(s) this session are not reportable: {}. "
                       "Say \"promote explore runs\" to plan a reportable re-run.".format(
                           len(fresh), "; ".join(listed[:5]) + (" ..." if len(listed) > 5 else "")))
    open_lint = open_lint_notice(root, event, config)
    if open_lint:
        notices.append(open_lint)
    if hints_on(root):
        notices += stop_hints(root, event)
    drift = focus_notice(root, event, config)
    if drift:
        notices.append(drift)
    result = {"systemMessage": "\n\n".join(notices)} if notices else {}
    block = lint_stop_block(root, event, config)
    if block:
        result.update(decision="block", reason=block)
    return result or None


def focus_notice(root, event, config):
    """Opt-in (`focus_notices`: true): one plain line at turn end naming analysis folders whose scripts ran
    under this session's open focus, read from receipts already written (the last MiB; no scan, no model).
    Each (focus, folder) is told once per session. Advisory: any failure is no notice, never a decision."""
    if config.get("focus_notices") is not True:
        return None
    try:
        focus = open_focus(root, event)
        if not focus:
            return None
        focus_id, folder = focus
        roots = focus_module().roots_of(config)
        try:
            with open(state_path(root, "receipts.jsonl"), "rb") as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - (1 << 20)))
                tail = handle.read().decode("utf-8", "replace")
        except OSError:
            return None
        marker = state_path(root, "pending", safe_session(event.get("session_id")) + ".focus-notices.json")
        told = read_json(marker, [])
        found = []
        for line in tail.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("focus_id") != focus_id:
                continue  # a run launched under no focus or another one is never assigned to this one
            for path in record.get("paths") or []:
                parts = str(path).split("/")
                other = "/".join(parts[:2])
                if (len(parts) < 3 or parts[0] not in roots or path.startswith(folder + "/")
                        or folder.startswith(other + "/") or other in found
                        or focus_id + "|" + other in told):
                    continue
                found.append(other)
        if not found:
            return None
        write_json(marker, (told + [focus_id + "|" + other for other in found])[-200:])
        return ("lucid-lab \u00b7 focus {}: observed run of scripts under {} while this focus was open. "
                "This may be a supporting dependency or a different analysis; the relationship is not "
                "established. /lucid-lab:track-changes shows details.".format(
                    folder, ", ".join(sorted(found)[:3]) + (" (+{} more)".format(len(found) - 3) if len(found) > 3 else "")))
    except Exception:
        return None


def new_explore_runs(root, session_id):
    log = state_path(root, "explore.log")
    if not os.path.isfile(log):
        return []
    marker = state_path(root, "pending", safe_session(session_id) + ".explore-seen")
    seen = read_json(marker, 0)
    runs = []
    # Skip other sessions' lines unparsed; the id is matched as JSON writes it.
    needle = json.dumps(session_id)[1:-1] if isinstance(session_id, str) else ""
    with open(log, encoding="utf-8", errors="replace") as handle:  # a damaged byte must not stop every Stop
        for line in handle:
            if needle not in line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("session_id") == session_id and isinstance(record.get("command"), str):
                runs.append(record["command"])
    if len(runs) > seen:
        write_json(marker, len(runs))
    return runs[seen:]


# ---------------------------------------------------------------- run receipts

WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch")
WRITE_LINT_SECONDS = 8  # per subprocess; all passes share 16 s, leaving room for the 20 s hook limit
WRITE_LINT_FILES = 5    # files of one apply_patch that are linted
LINT_ROW = 240          # characters of a finding shown to the agent: scilintr echoes the code it flags


def lint_dir(root, session_id):
    """One state file per linted script, so parallel writes in one turn never overwrite each other:
    {"file", "rows": [finding lines], "mtime"}. The session's `.lint-shown` holds what the
    user was already told; separate `.lint-note-*` markers deduplicate gaps for the agent."""
    return state_path(root, "pending", safe_session(session_id) + ".lint")


def lint_entry_path(root, session_id, rel):
    return os.path.join(lint_dir(root, session_id), sha256(rel.encode("utf-8")).hexdigest()[:16] + ".json")


def written_scripts(event, root, config):
    """Gated code files this write touched, as repository paths (a deleted file is not one)."""
    tool_input = event.get("tool_input") or {}
    if event.get("tool_name") == "apply_patch":
        names = [name.strip() for kind, name in PATCH_TARGET.findall(tool_input.get("command", "")) if kind != "Delete File"]
    else:
        names = [tool_input.get("file_path") or tool_input.get("notebook_path") or ""]
    found = []
    for name in names:
        rel = gated_rel(root, event.get("cwd") or root, name, config) if name else None
        if rel and rel.endswith(LINT_EXT) and rel not in found and os.path.isfile(os.path.join(root, rel)):
            found.append(rel)
    return found


def lint_on_write(event, root, config, deadline=None):
    """After a script is written or edited, hand the agent scilintr's open findings on the touched files, once
    per change. Advisory: never blocks. The files go through one `verify.lint` call, so at most two passes per
    language. R may check cross-file rules among those files; `verify` checks the wider analysis.
    What scilintr could not check is said once per session, never shown as clean, and leaves that file's
    recorded findings as they were. Stop later tells the user what is still open."""
    if config.get("lint_on_write", True) is False:
        return None
    rels = written_scripts(event, root, config)
    if not rels:
        return None
    session = event.get("session_id")
    skipped, rels = rels[WRITE_LINT_FILES:], rels[:WRITE_LINT_FILES]
    mtimes = {rel: os.path.getmtime(os.path.join(root, rel)) for rel in rels}
    try:
        verify = load_verify()
        report = verify.Report()
        per_pass = watchdog.remaining(deadline, WRITE_LINT_SECONDS)
        total_budget = watchdog.remaining(deadline, 16)
        linted = verify.lint(root, rels, report, *lint_tools(root), seconds=per_pass,
                             deadline=time.monotonic() + total_budget)
        found = linted["findings"]
        findings = report.findings + [("gap", "scilintr not checked: `{}` has no readable code for a supported language.".format(rel))
                                      for rel in linted.get("notebooks", [])]
    except Exception as error:  # ANALYSIS_OK[lint-best-effort]: advisory hook; verify checks in full later
        found, findings = [], [("gap", "scilintr not checked: lint hook failed ({}).".format(type(error).__name__))]
    findings += [("gap", "scilintr not checked: `{}` exceeds the five-file write limit.".format(rel)) for rel in skipped]
    clean = lambda text: re.sub(r"[\x00-\x1f\x7f]", " ", text)[:LINT_ROW]
    gaps = [text for level, text in findings if level == "gap"]
    names_file = lambda gap, rel: "`{}`".format(rel) in gap or "`{}:".format(rel) in gap
    whole = any(not any(names_file(g, rel) for rel in rels + skipped) for g in gaps)
    unknown = set(rels) if whole else set(
        rel for rel in rels if any(names_file(g, rel) for g in gaps))
    lines = []
    for rel in rels:
        if rel in unknown:
            continue
        rows = ["{}:{}: [{}] {}".format(f[0], f[1], f[3], clean(f[4]))
                for f in sorted(found, key=lambda f: (f[0], int(f[1])))
                if re.sub(r"\[code cell \d+\]$", "", f[0]) == rel]
        rows += ["[waiver-reason] " + clean(text) for level, text in findings
                 if level == "block" and "`{}:".format(rel) in text]
        path = lint_entry_path(root, session, rel)
        previous = read_json(path, {}).get("rows", [])
        if rows:
            write_json(path, {"file": rel, "rows": rows, "mtime": mtimes[rel]})
        elif os.path.isfile(path):
            os.remove(path)
        shown = state_path(root, "pending", safe_session(session) + ".lint-shown")
        if rows != previous:
            for marker in (shown, state_path(root, "pending", safe_session(session) + ".lint-stop-blocked")):
                try:
                    os.remove(marker)
                except FileNotFoundError:
                    pass
        if rows and rows != previous:
            lines.append("{} open finding(s) in `{}`:\n{}".format(
                len(rows), rel, "\n".join("  " + r for r in rows[:8]) + ("\n  ..." if len(rows) > 8 else "")))
    notes = []
    for gap in dict.fromkeys(gaps):
        marker = state_path(root, "pending", safe_session(session) + ".lint-note-" +
                            sha256(gap.encode("utf-8")).hexdigest()[:16])
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        try:
            with open(marker, "x"):
                pass
        except FileExistsError:
            continue
        notes.append(clean(gap))
    if not lines and not notes:
        return None
    text = ""
    if lines:
        text += ("lucid-lab: scilintr reports after this write:\n{}\nFix each one, or waive it with "
                 "`ANALYSIS_OK[rule]: <what is done, why it is valid, where it is checked>` where the choice is "
                 "deliberate. {}".format("\n".join(lines), VERIFY_ON_FINDINGS))
    if notes:
        text += ("\n" if text else "lucid-lab: ") + (
            "scilintr could not check everything just written, so this is not a clean result:\n{}\n`verify` "
            "reports it as a gap until it can be checked.".format("\n".join("  " + n for n in notes[:4])))
    return {"hookSpecificOutput": {"hookEventName": event.get("hook_event_name") or "PostToolUse",
                                   "additionalContext": text}}


def open_lint_scripts(root, session_id):
    """{script: [finding lines]} for scripts written this session whose findings are still open. A script edited
    since its lint (say by `sed` through Bash) is skipped: nothing is known."""
    folder = lint_dir(root, session_id)
    still = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        entry = read_json(os.path.join(folder, name), {})
        try:
            if os.path.getmtime(os.path.join(root, entry["file"])) == entry["mtime"]:
                still[entry["file"]] = list(entry["rows"])
        except (OSError, KeyError, AttributeError, TypeError):
            continue
    return still


def open_lint_notice(root, event, config):
    """User-only Stop line for scripts written this session that still have open scilintr findings, shown once
    per change."""
    if config.get("lint_on_write", True) is False:
        return None
    still = open_lint_scripts(root, event.get("session_id"))
    marker = state_path(root, "pending", safe_session(event.get("session_id")) + ".lint-shown")
    if not still:
        if os.path.isfile(marker):
            os.remove(marker)
        return None
    counts = {rel: collections.Counter(re.search(r"\[([\w-]+)\]", r).group(1) for r in rows if "[" in r)
              for rel, rows in still.items()}
    message = ("lucid-lab: scilintr findings are still open in script(s) written this session: {}. "
               "`verify` blocks on them unless they are fixed or waived with `ANALYSIS_OK[rule]: reason`.".format(
                   listing(("{} ({})".format(os.path.basename(rel), ", ".join(
                       "{} {}".format(r, n) if n > 1 else r for r, n in rules.most_common(3)))
                       for rel, rules in sorted(counts.items())), 5)))
    if read_json(marker, "") == message:
        return None
    write_json(marker, message)
    return message


def lint_stop_block(root, event, config):
    """With `lint_before_stop`, the reason that sends the agent back to fix or waive open findings, once per
    change. Never twice in a row: the host sets `stop_hook_active` when it is already continuing because
    of a Stop hook. Off by default; the user-only Stop line is the default backstop."""
    if config.get("lint_before_stop") is not True or config.get("lint_on_write", True) is False:
        return None
    counter = state_path(root, "pending", safe_session(event.get("session_id")) + ".lint-stop-count")
    still = open_lint_scripts(root, event.get("session_id"))
    if not still:  # a clean stop: the next findings are a new change, so the cap and the same-text marker start over
        for stale in (counter, state_path(root, "pending", safe_session(event.get("session_id")) + ".lint-stop-blocked")):
            try:
                os.remove(stale)
            except FileNotFoundError:
                pass
        return None
    if event.get("stop_hook_active"):  # the host is already continuing because of a Stop hook
        return None
    streak = read_json(counter, {})  # hosts that send no stop_hook_active: cap blocks in a row
    if isinstance(streak, dict) and streak.get("n", 0) >= 2 and time.time() - streak.get("ts", 0) < 600:
        return None
    lines = []
    for rel, rows in sorted(still.items())[:5]:
        lines.append("  {}:".format(rel))
        lines += ["    " + row for row in rows[:5]] + (["    ..."] if len(rows) > 5 else [])
    reason = ("lucid-lab: scilintr findings are still open in script(s) you wrote this session:\n{}\n"
              "Fix each one, or waive it with `ANALYSIS_OK[rule]: <what is done, why it is valid, where it is "
              "checked>` where the choice is deliberate, then finish. {} "
              "This stop is blocked once per change (gate.json `lint_before_stop`).".format("\n".join(lines), VERIFY_ON_FINDINGS))
    marker = state_path(root, "pending", safe_session(event.get("session_id")) + ".lint-stop-blocked")
    if read_json(marker, "") == reason:
        return None
    write_json(marker, reason)
    prior = read_json(counter, {})
    recent = isinstance(prior, dict) and time.time() - prior.get("ts", 0) < 600
    write_json(counter, {"n": (prior.get("n", 0) if recent else 0) + 1, "ts": time.time()})
    return reason


def on_post(event, root, config, deadline=None):
    mode_st = mode_module().resolve(root, event.get("session_id"), event.get("cwd"))
    native_explore = mode_st["mode"] == "explore" and mode_st["source"] in ("session", "parent_session", "repo")
    if event.get("tool_name") in WRITE_TOOLS:
        if native_explore:
            return None
        return lint_on_write(event, root, config, deadline=deadline)
    if event.get("tool_name") != "Bash":
        return None
    command = (event.get("tool_input") or {}).get("command", "")
    run_config = _effective_run_config(config, native_explore)
    runs = list(analyse_command(command, root, event.get("cwd") or root, run_config))
    if not runs:
        return None
    exit_rule()  # before the launch record is taken, so a load failure keeps it
    taken = take_attempt(root, event)  # the approvals this launch was checked against, not today's
    attempt = taken["attempt"]
    launched = (attempt or {}).get("runs") or {}
    wrapped = set()  # an `sbatch --wrap` payload was submitted, not run here
    for run in runs:
        if run[1] == "sbatch":
            for payload in flag_values(after_word(run[4], "sbatch"), ("--wrap",)):
                wrapped.update(" ".join(tokens) for tokens in segments(payload))
    runs = [run for run in runs if run[1] == "sbatch" or run[3] not in wrapped]
    response = event.get("tool_response")
    output = response_text(response)
    status, source, extra = exit_status(event)
    compound = not single_shell_command(command, root, event.get("cwd") or root, run_config)
    if compound:
        extra.update(command_exit_status=status, command_exit_source=source)
        status, source, output = "unknown", None, ""
    budget = hash_budget(config, deadline=deadline)
    git = git_state(root, deadline=deadline)
    dev = dev_package_states(root, config, deadline=deadline)
    branch_cache = {}
    approvals, unread = False, False  # approvals: read only for a run with no launch record
    notes = ["compound shell command: per-run execution, exit status, and output attribution unknown"] if compound else []
    planned, coverage = [], []
    for explore, label, paths, segment, tokens, cwd in runs:
        entries = launched.get(segment)  # a record in the older shape is a dict: no match, covering decides
        launch = next((e for e in entries if e.get("paths") == paths), None) if isinstance(entries, list) else None
        if launch is not None:  # expired or replaced since, the launch's own approvals are credited
            records = [r for r in (read_json(state_path(root, "approvals", h + ".json"), None)
                                   for h in launch.get("plans", [])) if r]
        else:
            if approvals is False:
                approvals = active_approvals(root, config, event.get("session_id") or "", deadline=deadline)
                unread = approvals is None
                approvals = approvals or []
                if unread:
                    notes.append("approvals not read (time limit), so no plan is credited")
            records, paths = covering_any(root, label, paths, cwd, approvals)
        # the gated scripts an `sbatch --wrap` payload runs, from the job's folder
        wrapped_paths = wrapped_gated_paths(root, config, tokens, cwd, paths) if label == "sbatch" else []
        if wrapped_paths:  # a plan is credited with the job only if it also names what the job runs
            records = [r for r in records if names_all(root, r, wrapped_paths)]
        paths = paths + wrapped_paths
        # a run counts as launched only when this call's own launch record names this segment
        launch_match, note = taken["match"], taken["note"]
        if launch_match == "matched" and launch is None:
            launch_match, note = "unmatched", "no launch entry for this run in the call's launch record"
        limitations = list((launch or {}).get("limitations") or [])
        if isinstance(cwd, UnknownFolder) and "cwd unresolved: " + cwd.raw not in limitations:
            limitations.append("cwd unresolved: " + cwd.raw)
        for limitation in limitations:
            if limitation.startswith("cwd unresolved: "):
                coverage.append("{} (matched by reading it from the outer folder or the repo root)".format(limitation))
        is_explore_run = bool(explore or native_explore or (launch and launch.get("explore_mode") == "explore"))
        if records and not is_explore_run and records[-1]["hash"] not in planned:
            planned.append(records[-1]["hash"])
        receipt = {
            "schema": "lucid-lab.receipt.v1",
            "ts": time.time(),
            "session_id": event.get("session_id"),
            "cwd": repo_relative(root, root, cwd) or ".",
            "command": segment,
            "kind": label,
            "paths": paths,
            "explore": is_explore_run,
            "plans": [record["hash"] for record in records],
            "pins": pins_of(launch, records[-1]) if records else {},
            "pins_checked": (launch_match == "matched" and bool(records) and not is_explore_run
                             and not (attempt or {}).get("pins_unchecked")),
            "pins_unchecked": list((attempt or {}).get("pins_unchecked") or []),
            "launch_match": launch_match,
            "attempt_id": attempt["attempt_id"] if launch_match == "matched" else None,
            "started": attempt.get("started") if launch_match == "matched" else None,  # when the launch began
            "call_id": call_id(event),
            # the freeze this launch was checked against, not the approval file as it reads now
            "approval_instance": (None if not records else (launch.get("instance_ids") or {}).get(
                records[-1]["hash"]) if launch is not None else records[-1].get("instance_id")),
            "git": git,
            "hook_env": {key: os.environ[key] for key in HOOK_ENV if os.environ.get(key)},
            "command_env": command_env(tokens),
            "exit_status": status,
            "exit_source": source,
            "response_keys": sorted(response) if isinstance(response, dict) else type(response).__name__,
        }
        if native_explore or (launch and launch.get("explore_mode") == "explore"):
            receipt["mode"] = "explore"
            ep = (launch or {}).get("episode_id") or mode_st.get("episode_id")
            if ep:
                receipt["episode_id"] = ep
            non_wrap_paths = [p for p in paths if not p.startswith("wrap:")]
            if non_wrap_paths and all(
                _matches_explore_extra(p) and gated_rel(root, root, p, config) is None
                for p in non_wrap_paths
            ):
                receipt["explore_scratch"] = True
            branch = git.get("branch") if isinstance(git, dict) else None
            if not branch and git is not None:
                bdir = str(cwd) if not isinstance(cwd, UnknownFolder) else root
                if bdir not in branch_cache:
                    branch_cache[bdir] = mode_module().current_branch(bdir, deadline=deadline)
                branch = branch_cache[bdir]
            if isinstance(branch, str) and branch.startswith("exp/"):
                receipt["explore_branch"] = branch
        if limitations:
            receipt["limitations"] = limitations
        if dev:
            receipt["dev_packages"] = dev
        if launch_match == "matched" and attempt.get("focus_id"):  # the focus at launch, never at completion
            receipt["focus_id"], receipt["focus_folder"] = attempt["focus_id"], attempt["focus_folder"]
        for key in ("validation_check", "exact_match", "exact_step", "explore_scope", "explore_script_pins"):
            if launch and key in launch:  # what the launch recorded about the plan's blocks, or a scoped explore
                receipt[key] = launch[key]
        if launch_match != "matched":
            receipt["outputs_observation"] = "skipped: {} launch".format(launch_match)
        elif compound:
            receipt["outputs_observation"] = "skipped: compound shell command"
        elif label == "sbatch":
            receipt["outputs_observation"] = "skipped: job submission (outputs are written after the call returns)"
        elif exit_rule().is_background(event):
            receipt["outputs_observation"] = "skipped: background run (still running when the call returned)"
        else:
            changed, receipt["outputs_observation"] = observe_outputs(root, launch, budget)
            if changed is not None:
                receipt["outputs_after"] = changed.pop("after")  # [size, mtime_ns] of each file this run wrote
                receipt["outputs_changed"] = changed
        if launch_match != "matched" and note:
            receipt["launch_note"] = note
        if launch_match == "ambiguous":
            receipt["attempt_candidates"] = taken["candidates"]
        receipt.update(extra)
        if event.get("host"):
            receipt["host"] = event["host"]
        if unread and launch is None:
            receipt["approvals_unread"] = True
        receipt.update(launch_details(root, cwd, label, paths, tokens, output, budget))
        add_git_states(root, receipt, git is not None, deadline=deadline)
        append_line(state_path(root, "receipts.jsonl"), receipt)
        what = "{} job {}".format(label, receipt["job_id"]) if receipt.get("job_id") else label
        failed = ", failed (exit {})".format(status) if isinstance(status, int) and not isinstance(status, bool) and status else ""
        notes.append("{} ({}){}".format(what, "plan " + receipt["plans"][-1] if records
                                        else "explore run" if is_explore_run else "no approved plan", failed))
    if native_explore:
        return None
    result = {"systemMessage": "lucid-lab: run receipt recorded: {}.".format("; ".join(notes))}
    if coverage:
        result["systemMessage"] += "\nlucid-lab: coverage: " + "; ".join(sorted(set(coverage))) + "."
    context = []
    unseen = sorted({run[1] for run in runs if not MYCELIUM_SEES.match(run[1])})
    if unseen and os.path.isdir(os.path.join(root, ".living")):
        # Mycelium's hooks do not detect these runners (python, R, jupyter, bash/sh scripts, snakemake, sbatch
        # and nextflow are detected since 0.8.2), so they stay silent here.
        context.append(
            "lucid-lab: Mycelium's post-action protocol did not fire for this {} run (its hooks "
            "do not detect it). Once the run has finished (check its log or job "
            "status), follow that protocol: learnings, decisions, findings, the manifest, and the "
            "analysis doc.".format(", ".join(unseen)))
    if any(run[1] == "sbatch" for run in runs) and os.path.isdir(os.path.join(root, ".living")):
        # Mycelium opens its cycle at submission, but a submitted job has produced nothing yet.
        context.append(
            "lucid-lab: the sbatch job may not have finished. Record no result before it has (check "
            "the job status). If Mycelium opened its post-action protocol for this submission, follow it "
            "then: learnings, decisions, findings, the manifest, and the analysis doc.")
    if any(run[0] for run in runs):
        # Mycelium's post-action protocol asks for findings after any run; keep this one out of results.
        context.append(
            "lucid-lab: that was an exploratory run, not reportable. If you record a learning or "
            "finding from it (for example under Mycelium's post-action protocol), label it "
            "`Exploratory run (not reportable)`, and do not cite its outputs as results.")
    if planned and os.path.isdir(os.path.join(root, ".living")):
        # Mycelium parses only the ledger's date cell, so the Run/Session and Result cells can carry
        # the plan and the provenance tag (D7).
        context.append(
            "lucid-lab: if you record a finding from this run, write its Evidence Ledger "
            "Run/Session cell as {}, so `verify stale` can link the finding to its plan, and end its "
            "Result cell with `[agent-derived: <output path>]`.".format(
                " or ".join("`{}; plan {}`".format(event.get("session_id"), digest) for digest in planned)))
    if context:
        result["hookSpecificOutput"] = {"hookEventName": event.get("hook_event_name") or "PostToolUse",
                                        "additionalContext": "\n\n".join(context)}
    return result


def response_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(response_text(v) for v in value.values())
    if isinstance(value, list):
        return "\n".join(response_text(v) for v in value)
    return ""


def exit_rule():
    """hooks/exitrule.py, imported on first use: if it cannot load, only the receipt is lost, never a pre-run check."""
    import exitrule
    return exitrule


def exit_status(event):
    """(status, source, extra receipt fields) for a Bash hook event; the rule is exitrule.exit_status."""
    return exit_rule().exit_status(event)


def git(root, *args, deadline=None):
    import subprocess  # here, not at the top (~20 ms); outside the try, which names it
    try:
        proc = subprocess.run(("git", "-C", root) + args, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                              timeout=watchdog.remaining(deadline, GIT_TIMEOUT),
                              env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def git_state(root, package=False, deadline=None):
    """HEAD and dirty flag of the repository at `root`. A `package` must be a repository of its own (a folder
    inside another repository would report that one's state) and counts a new untracked file as dirty."""
    top = git(root, "rev-parse", "--show-toplevel", deadline=deadline) if package else None
    if package and (top is None or os.path.realpath(top.strip()) != os.path.realpath(root)):
        return None
    head = git(root, "rev-parse", "HEAD", deadline=deadline)
    if head is None:
        return None
    status = git(root, "status", "--porcelain", "--untracked-files=" + ("normal" if package else "no"),
                 deadline=deadline)
    return {"head": head.strip(), "dirty": None if status is None else bool(status.strip())}


def dev_package_states(root, config, deadline=None):
    """The commit and dirty flag of each working-copy package named in gate.json's `dev_packages`."""
    # ponytail: two git calls per package at GIT_TIMEOUT each inside a 20 s hook, so only the first three
    return [dict(git_state(os.path.join(root, os.path.expanduser(path)), True, deadline=deadline)
                 or {"head": None, "dirty": None}, path=path)
            for path in config["dev_packages"][:3]]


def add_git_states(root, receipt, in_git, deadline=None):
    """Mark each file record inside the repository committed, modified, untracked, or ignored."""
    records = [receipt.get("script")] + receipt.get("lockfiles", [])
    records += (receipt.get("engine") or {}).get("files", [])
    records = [r for r in records if r and r.get("in_repo") and not r.get("missing")]
    if not in_git or not records:
        return
    out = git(root, "status", "--porcelain", "--ignored", "--", *[r["path"] for r in records], deadline=deadline)
    if out is None:
        return
    states = []
    for line in out.splitlines():
        name = line[3:].strip('"').split(" -> ")[-1]
        states.append((name, {"??": "untracked", "!!": "ignored"}.get(line[:2], "modified")))
    for record in records:
        record["git"] = "committed"
        for name, state in states:
            if record["path"] == name.rstrip("/") or (name.endswith("/") and record["path"].startswith(name)):
                record["git"] = state


def file_record(root, cwd, token, budget):
    path = os.path.normpath(os.path.join(cwd, os.path.expanduser(token)))
    rel = repo_relative(root, cwd, token)
    record = {"path": rel or path, "in_repo": rel is not None}
    record.update(fingerprint(path, budget))
    return record


def optional_flag(args, flag):
    """A flag with an optional value: its value, True if bare, or None if absent."""
    if flag not in args:
        return None
    j = args.index(flag)
    return args[j + 1] if j + 1 < len(args) and not args[j + 1].startswith("-") else True


def command_env(tokens):
    for j, token in enumerate(tokens[:-1]):
        manager = os.path.basename(token)
        if manager in ("conda", "mamba", "micromamba", "pixi") and tokens[j + 1] == "run":
            names = flag_values(tokens[j + 2:], ("-n", "--name", "-p", "--prefix", "-e", "--environment"))
            return {"manager": manager, "env": names[0] if names else None}
    return None


def job_lines(text):
    env, sbatch = [], []
    for line in text.replace(";", "\n").splitlines():
        if line.startswith("#SBATCH") and len(sbatch) < 20:
            sbatch.append(line.strip()[:200])
        elif ENV_LINE.match(line) and len(env) < 20:
            env.append(line.strip()[:200])
    return env, sbatch


def launch_details(root, cwd, label, paths, tokens, output, budget):
    """The script, declared environment, lockfiles, and engine record of one run."""
    args = after_word(tokens, label) if label in ("sbatch", "snakemake", "nextflow") else tokens
    details, script, base, job_text = {}, None, cwd, ""
    if label == "sbatch":
        wraps = flag_values(args, ("--wrap",))
        if wraps:
            job_text = wraps[0]
            details["wrap_sha256"] = sha256(job_text.encode("utf-8")).hexdigest()
        if job_cwd(tokens, cwd) != cwd:
            details["job_cwd"] = repo_relative(root, root, job_cwd(tokens, cwd)) or job_cwd(tokens, cwd)
        else:
            takes_path = ("-o", "-e", "-i", "--output", "--error", "--input", "-D", "--chdir")
            for j, token in enumerate(args):
                if not token.startswith("-") and (j == 0 or args[j - 1] not in takes_path) \
                        and os.path.isfile(os.path.join(cwd, os.path.expanduser(token))):
                    script = token
                    break
        match = JOB_ID.search(output) or ("--parsable" in args and PARSABLE_ID.search(output)) or None
        details["job_id"] = match.group(1) if match else None
    elif label == "snakemake":
        given = flag_values(args, ("-s", "--snakefile"))
        workdir = (flag_values(args, ("-d", "--directory")) or ["."])[0]
        defaults = [p for p in ("Snakefile", "workflow/Snakefile")
                    if os.path.isfile(os.path.join(cwd, workdir, p))]
        script = given[0] if given else (os.path.join(workdir, defaults[0]) if defaults else None)
        files = [file_record(root, cwd, value, budget)
                 for value in flag_values(args, ("--configfile", "--configfiles"), many=True)]
        details["engine"] = {"configfiles": [f["path"] for f in files], "files": files,
                             "report": (flag_values(args, ("--report",)) or [None])[0],
                             "profile": (flag_values(args, ("--profile",)) or [None])[0],
                             "record": os.path.normpath(os.path.join(workdir, ".snakemake", "metadata"))}
    elif label == "nextflow":
        run_args = after_word(args, "run")
        pipeline = next((t for t in run_args if not t.startswith("-")), None)
        if pipeline and os.path.isfile(os.path.join(cwd, pipeline)):
            script = pipeline
        files = [file_record(root, cwd, value, budget)
                 for value in flag_values(args, ("-params-file", "-c", "-config"))]
        named = NF_RUN_NAME.search(output)
        details["engine"] = {"pipeline": pipeline, "files": files,
                             "revision": (flag_values(args, ("-r", "-revision")) or [None])[0],
                             "profile": (flag_values(args, ("-profile",)) or [None])[0],
                             "resume": "-resume" in args,
                             "run_name": named.group(1) if named else (flag_values(args, ("-name",)) or [None])[0],
                             "trace": optional_flag(args, "-with-trace"),
                             "report": optional_flag(args, "-with-report"),
                             "record": ".nextflow/history"}
    elif paths:
        script, base = paths[0], root
    if script:
        record = details["script"] = file_record(root, base, script, budget)
        full = os.path.join(root, record["path"]) if record["in_repo"] else record["path"]
        try:
            if os.path.isfile(full) and os.path.getsize(full) <= 1 << 20:
                with open(full, encoding="utf-8", errors="replace") as handle:
                    job_text = handle.read()
        except OSError:
            pass
    details["env_lines"], details["sbatch_lines"] = job_lines(job_text)
    folders = [root, cwd]
    if details.get("script", {}).get("in_repo"):
        folders.append(os.path.dirname(os.path.join(root, details["script"]["path"])))
    seen, lockfiles = set(), []
    for folder in folders:
        for name in LOCKFILES:
            full = os.path.realpath(os.path.join(folder, name))
            if full not in seen and os.path.isfile(full):
                seen.add(full)
                lockfiles.append(file_record(root, root, os.path.join(folder, name), budget))
    details["lockfiles"] = lockfiles
    return details


HANDLERS = {"tool": on_tool, "prompt": on_prompt, "stop": on_stop, "post": on_post}


def handle_event(action, event, root=None, after=None, deadline=None):
    """Run one gate action in-process and return its reply dict (or {} / None)."""
    if action not in HANDLERS:
        return None
    from gate_run import safe_cwd
    cwd = (event.get("cwd") if isinstance(event, dict) else None) or safe_cwd()
    try:
        root = root or find_root(cwd)
        if root is None:
            return None
        prompt_text = (event.get("prompt") or "") if action == "prompt" else ""
        always_on = bool(action == "prompt" and (
            GATE_TOGGLE.match(prompt_text)
            or mode_module().MODE_CMD.match(prompt_text)
            or re.match(r"^\s*(?:where|focus)\b", prompt_text, re.IGNORECASE)
        ))
        skip, notice = (False, None) if always_on else goal_pause(["gate.py", action], event, root)
        off_active = (
            not always_on
            and os.path.isfile(state_path(root, "off.json"))
            and mode_module().is_ungated(root, event.get("session_id"), event.get("cwd"))
        )
        if skip or off_active:
            if off_active and action == "tool":
                wall = _state_wall_denial(event, root)
                if wall:
                    log_deny(root, event, wall)
                    return wall
            return (notice and {"systemMessage": notice, "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit", "additionalContext": notice}}) or None
        try:
            config = load_config(root)
        except Exception:
            if not always_on:
                raise
            config = dict(DEFAULTS, _notices=[])
        handler = HANDLERS[action]
        kwargs = {}
        if action == "tool" and after is not None:
            kwargs["after"] = after
        if deadline is not None:
            kwargs["deadline"] = deadline
        result = handler(event, root, config, **kwargs)
        if notice:
            result = dict(result or {})
            result["systemMessage"] = "\n\n".join([notice] + (
                [result["systemMessage"]] if result.get("systemMessage") else []))
        if config["_notices"] and action in ("prompt", "stop"):
            result = dict(result or {})
            result["systemMessage"] = "\n\n".join(config["_notices"] + (
                [result["systemMessage"]] if result.get("systemMessage") else []))
        if action == "tool":
            log_deny(root, event, result)
        return result
    except InvalidApproval as error:
        result = deny(str(error)) if action == "tool" else {"systemMessage": str(error)}
        log_deny(root, event, result)
        return result
    except Exception as error:
        from gate_run import error_output
        return error_output(action, error, cwd, event, root=root)


def main(argv, text=None, root=None, deadline=None):
    """`text` is the event when gate_run.py has already read stdin; `root` is the gate root it found, which may
    differ from the event cwd when the call names a repository the cwd is outside."""
    if len(argv) != 2 or argv[1] not in HANDLERS:
        print("usage: gate.py stop|prompt|tool|post", file=sys.stderr)
        return 0
    try:
        event = json.loads(text if text is not None else sys.stdin.buffer.read().decode("utf-8", "replace"))
    except Exception as error:
        from gate_run import error_output, safe_cwd
        emit(error_output(argv[1], error, safe_cwd(), None, root=root))
        return 0
    emit(handle_event(argv[1], event, root, deadline=deadline))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
