#!/usr/bin/env python3
"""Dual-mode state resolver and command handler (`mindful` vs `explore`) for Lucid Lab.

Stores session/repo mode outside the frozen 25-key `.lucid-lab/gate.json`:
  - `.lucid-lab/mode/<safe_session>.json` (session-scoped; auto-decays to `mindful` on new sessions)
  - `.lucid-lab/mode/repo.json` (repo-wide override; session file wins over repo file)

Schema: `lucid-lab.mode.v1` (`schema_version: 1`). Stdlib only; Python 3.12+.

CLI (read-only status; mode switches require exact user-typed prompts in chat):
  hooks/ll mode status [--repo DIR] [--session ID] [--json]
"""

import argparse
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

import stateio  # noqa: E402
import watchdog  # noqa: E402

SCHEMA = "lucid-lab.mode.v1"
SCHEMA_VERSION = 1
STATE_DIR = ".lucid-lab"
MODE_DIR = "mode"
VALID_MODES = ("mindful", "explore")
VALID_FLOORS = ("standard", "unsafe")
HEX8 = re.compile(r"^[0-9a-f]{8}$", re.IGNORECASE)
MODE_CMD = re.compile(r"^\s*mode\s+(explore|mindful|status|preview|harness)(?:\s+([^\n]+?))?\s*[.!]?\s*$", re.IGNORECASE)
MODE_NEAR = re.compile(r"^\s*mode(?:\s+(?:--?\w+|explor\w*|mindf\w*|stat\w*|prev\w*|harn\w*|auto|off|on))?\s*[.!]?\s*$", re.IGNORECASE)
SPAWNS_TAIL_BYTES = 512 * 1024
GIT_TIMEOUT = 4.0
MAX_PARENT_DEPTH = 3
AIRLOCK_IGNORE_PREFIXES = (".lucid-lab/", ".lucid-lab-artifacts/", "_explore/", "exp/")

HOST_CAPABILITIES = {
    "antigravity": {
        "hooks": "full",
        "enforced": [
            "plan gate",
            "state wall",
            "safety fuse",
            "write_scope",
            "step breakpoints",
            "spawn envelope & cross-vendor judge",
            "model routing",
            "goal bridge",
        ],
        "prompt_only": [],
    },
    "claude": {
        "hooks": "standard",
        "enforced": [
            "plan gate",
            "state wall",
            "safety fuse",
            "write_scope",
            "step breakpoints",
            "loop guard",
            "companions",
            "task tracker",
        ],
        "prompt_only": [
            "spawn envelope & cross-vendor judge (Antigravity-only)",
            "model routing (Antigravity-only)",
            "goal bridge (Antigravity-only)",
        ],
    },
    "codex": {
        "hooks": "standard",
        "enforced": [
            "plan gate",
            "state wall",
            "safety fuse",
            "write_scope",
            "step breakpoints",
            "loop guard",
            "companions",
        ],
        "prompt_only": [
            "exit status (unknown)",
            "spawn envelope & cross-vendor judge (Antigravity-only)",
            "model routing (Antigravity-only)",
            "goal bridge (Antigravity-only)",
            "task tracker",
        ],
    },
    "opencode": {
        "hooks": "standard",
        "enforced": [
            "plan gate",
            "state wall",
            "safety fuse",
            "write_scope",
            "step breakpoints",
            "loop guard",
            "companions",
            "timeout on_error",
        ],
        "prompt_only": [
            "SessionStart banner",
            "spawn envelope & cross-vendor judge (Antigravity-only)",
            "model routing (Antigravity-only)",
            "goal bridge (Antigravity-only)",
            "task tracker",
        ],
    },
}


def safe_session(session_id):
    """Match gate.safe_session so session state filenames stay identical across modules."""
    return stateio.safe_session(session_id)


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data
    except (OSError, ValueError):
        return default


def _read_json_checked(path):
    """Return (data, error_or_none) for a JSON file."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def _is_initialized(root):
    """True when `.lucid-lab/gate.json` exists in `root` or its worktree common root (zero disk writes)."""
    return any(os.path.isfile(os.path.join(base, STATE_DIR, "gate.json")) for base in _candidate_roots(root))


def _mode_dir(root):
    return os.path.join(root, STATE_DIR, MODE_DIR)


def session_mode_path(root, session_id):
    return os.path.join(_mode_dir(root), safe_session(session_id) + ".json")


def repo_mode_path(root):
    return os.path.join(_mode_dir(root), "repo.json")


def _common_root(root):
    """If `root` is a git worktree whose `.git` is a file, resolve the main repository root (stdlib-only)."""
    if not root:
        return None
    git_marker = os.path.join(root, ".git")
    if not os.path.isfile(git_marker):
        return None
    try:
        with open(git_marker, encoding="utf-8", errors="replace") as handle:
            line = handle.readline().strip()
    except OSError:
        return None
    if not line.lower().startswith("gitdir:"):
        return None
    gitdir = line.split(":", 1)[1].strip()
    if not os.path.isabs(gitdir):
        gitdir = os.path.normpath(os.path.join(root, gitdir))
    commondir_file = os.path.join(gitdir, "commondir")
    common_git = None
    if os.path.isfile(commondir_file):
        try:
            with open(commondir_file, encoding="utf-8", errors="replace") as handle:
                rel_common = handle.readline().strip()
            if rel_common:
                common_git = rel_common if os.path.isabs(rel_common) else os.path.normpath(os.path.join(gitdir, rel_common))
        except OSError:
            common_git = None
    if not common_git:
        parts = os.path.normpath(gitdir).split(os.sep)
        if len(parts) >= 3 and parts[-2] == "worktrees":
            common_git = os.sep.join(parts[:-2]) or os.sep
    if not common_git:
        return None
    main_root = os.path.dirname(os.path.normpath(common_git))
    if not main_root or os.path.realpath(main_root) == os.path.realpath(root):
        return None
    if os.path.isdir(os.path.join(main_root, STATE_DIR)):
        return main_root
    return None


def _candidate_roots(root):
    if not root:
        return []
    roots = [root]
    common = _common_root(root)
    if common:
        roots.append(common)
    return roots


def _read_tail_jsonl(path, max_bytes=SPAWNS_TAIL_BYTES):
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


def _parent_session_id(base_root, session_id):
    """Find parent_conversation_id for `session_id` from `.lucid-lab/spawns.jsonl`, if recorded."""
    if not base_root or not session_id:
        return None
    spawns_path = os.path.join(base_root, STATE_DIR, "spawns.jsonl")
    if not os.path.isfile(spawns_path):
        return None
    target = str(session_id).lower()
    rows = _read_tail_jsonl(spawns_path)
    for row in reversed(rows):
        children = row.get("child_conversation_ids")
        if not isinstance(children, list) or not children:
            continue
        if any(isinstance(c, str) and c.lower() == target for c in children):
            parent = row.get("parent_conversation_id")
            if isinstance(parent, str) and parent and parent.lower() != target:
                return parent
    return None


def _normalize_record(rec, source, scope_default="session", inherited_from=None, legacy_prefix_required=False, warning=None):
    mode = rec.get("mode") if isinstance(rec, dict) and rec.get("mode") in VALID_MODES else "mindful"
    floor = rec.get("safety_floor") if isinstance(rec, dict) and rec.get("safety_floor") in VALID_FLOORS else "standard"
    plan_scope = rec.get("plan_scope") if isinstance(rec, dict) and isinstance(rec.get("plan_scope"), dict) else None
    if plan_scope and not plan_scope.get("hash"):
        plan_scope = None
    return {
        "mode": mode,
        "source": source,
        "scope": (rec.get("scope") if isinstance(rec, dict) and rec.get("scope") in ("session", "repo") else scope_default),
        "episode_id": rec.get("episode_id") if isinstance(rec, dict) and isinstance(rec.get("episode_id"), str) else None,
        "plan_scope": plan_scope,
        "safety_floor": floor,
        "explore_base_head": rec.get("explore_base_head") if isinstance(rec, dict) and isinstance(rec.get("explore_base_head"), str) else None,
        "session_id": rec.get("session_id") if isinstance(rec, dict) else None,
        "activated_at": rec.get("activated_at") if isinstance(rec, dict) else None,
        "inherited_from": inherited_from,
        "legacy_prefix_required": bool(legacy_prefix_required),
        "warning": warning,
    }


def default_state(session_id=None):
    return {
        "mode": "mindful",
        "source": "default",
        "scope": "default",
        "episode_id": None,
        "plan_scope": None,
        "safety_floor": "standard",
        "explore_base_head": None,
        "session_id": session_id,
        "activated_at": None,
        "inherited_from": None,
        "legacy_prefix_required": False,
        "warning": None,
    }


def _corrupt_state(session_id, scope, source, path, detail):
    st = default_state(session_id)
    st["scope"] = scope
    st["source"] = source
    st["warning"] = "corrupt mode file ({}): {}; failing closed to mindful".format(
        os.path.basename(path), detail
    )
    return st


def resolve(root, session_id=None, cwd=None):
    """Resolve active mode in O(1) stat/read calls.

    Precedence:
      1. Session mode file (`.lucid-lab/mode/<safe_session>.json`) in `root` or common worktree root
      2. Parent session explore inheritance via `spawns.jsonl` (only when `.lucid-lab/mode/` exists)
      3. Repo mode file (`.lucid-lab/mode/repo.json`)
      4. Legacy `.lucid-lab/off.json` (`source="legacy_off"`)
      5. Legacy `.lucid-lab/explore-grants/<safe_session>.json` (`source="legacy_explore"`, keeps prefix rule)
      6. Default `mindful`

    Corrupt JSON in a session or repo mode file fails closed immediately to `mindful` with a diagnostic warning.
    """
    if not root:
        return default_state(session_id)

    roots = _candidate_roots(root)

    # 1. Explicit session mode file (`root` wins over worktree `_common_root`).
    if session_id:
        for base in roots:
            spath = session_mode_path(base, session_id)
            if os.path.isfile(spath):
                rec, err = _read_json_checked(spath)
                if err is not None:
                    return _corrupt_state(session_id, "session", "corrupt_session", spath, err)
                if not isinstance(rec, dict) or rec.get("mode") not in VALID_MODES:
                    return _corrupt_state(session_id, "session", "corrupt_session", spath, "invalid mode record")
                return _normalize_record(rec, source="session", scope_default="session")

    # 2. Child-session inheritance from parent explore session via spawns.jsonl.
    if session_id:
        for base in roots:
            if not os.path.isdir(_mode_dir(base)):
                continue
            cur = session_id
            seen = {str(session_id).lower()}
            for _ in range(MAX_PARENT_DEPTH):
                parent = _parent_session_id(base, cur)
                if not parent or parent.lower() in seen:
                    break
                seen.add(parent.lower())
                ppath = session_mode_path(base, parent)
                if os.path.isfile(ppath):
                    rec, err = _read_json_checked(ppath)
                    if err is None and isinstance(rec, dict) and rec.get("mode") == "explore":
                        return _normalize_record(rec, source="parent_session", scope_default="session", inherited_from=parent)
                    break
                cur = parent

    # 3. Repo-wide mode override (`root` wins over worktree `_common_root`).
    for base in roots:
        rpath = repo_mode_path(base)
        if os.path.isfile(rpath):
            rec, err = _read_json_checked(rpath)
            if err is not None:
                return _corrupt_state(session_id, "repo", "corrupt_repo", rpath, err)
            if not isinstance(rec, dict) or rec.get("mode") not in VALID_MODES:
                return _corrupt_state(session_id, "repo", "corrupt_repo", rpath, "invalid mode record")
            return _normalize_record(rec, source="repo", scope_default="repo")

    # 4. Legacy off.json (`gate off`).
    for base in roots:
        if os.path.isfile(os.path.join(base, STATE_DIR, "off.json")):
            return {
                "mode": "explore",
                "source": "legacy_off",
                "scope": "repo",
                "episode_id": None,
                "plan_scope": None,
                "safety_floor": "standard",
                "explore_base_head": None,
                "session_id": session_id,
                "activated_at": None,
                "inherited_from": None,
                "legacy_prefix_required": False,
                "warning": None,
            }

    # 5. Legacy explore-grants/<session>.json (`allow explore`).
    if session_id:
        for base in roots:
            gpath = os.path.join(base, STATE_DIR, "explore-grants", safe_session(session_id) + ".json")
            if os.path.isfile(gpath):
                grant = _read_json(gpath, {})
                scope = grant.get("scope") if isinstance(grant, dict) and isinstance(grant.get("scope"), dict) else None
                if scope and not scope.get("hash"):
                    scope = None
                return {
                    "mode": "explore",
                    "source": "legacy_explore",
                    "scope": "session",
                    "episode_id": None,
                    "plan_scope": scope,
                    "safety_floor": "standard",
                    "explore_base_head": None,
                    "session_id": session_id,
                    "activated_at": grant.get("granted_at") if isinstance(grant, dict) else None,
                    "inherited_from": None,
                    "legacy_prefix_required": True,
                    "warning": None,
                }

    return default_state(session_id)


def is_explore(root, session_id=None, cwd=None):
    return resolve(root, session_id, cwd)["mode"] == "explore"


def is_native_explore(root, session_id=None, cwd=None):
    """True for `mode explore` (session, inherited parent, or repo); False for legacy `off.json` / `allow explore`."""
    st = resolve(root, session_id, cwd)
    return st["mode"] == "explore" and st["source"] in ("session", "parent_session", "repo")


def is_ungated(root, session_id=None, cwd=None):
    """True when the approval gate is off for this session/repo (`mode explore` or legacy `gate off`)."""
    st = resolve(root, session_id, cwd)
    return st["mode"] == "explore" and not st["legacy_prefix_required"]


def is_mindful(root, session_id=None, cwd=None):
    return resolve(root, session_id, cwd)["mode"] == "mindful"


def _new_episode_id():
    return "exp-{}-{}".format(time.strftime("%Y%m%d"), os.urandom(3).hex())


def _git_output(root, *args, deadline=None):
    try:
        proc = subprocess.run(
            ["git", "-C", root] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            timeout=watchdog.remaining(deadline, GIT_TIMEOUT),
            env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _git_head(root, deadline=None):
    out = _git_output(root, "rev-parse", "HEAD", deadline=deadline)
    return out.strip() if out and out.strip() else None


def current_branch(cwd, deadline=None):
    """Return current git branch name for `cwd`, or None if detached/non-git."""
    out = _git_output(cwd, "rev-parse", "--abbrev-ref", "HEAD", deadline=deadline)
    if not out:
        return None
    branch = out.strip()
    return None if not branch or branch == "HEAD" else branch


def reentry_airlock(root, prev_state, deadline=None):
    """Concise summary of workspace edits/commits accumulated during an explore episode on return to mindful."""
    if not root or not isinstance(prev_state, dict) or prev_state.get("mode") != "explore":
        return None
    dirty = []
    porcelain = _git_output(root, "status", "--porcelain", deadline=deadline)
    if porcelain:
        for line in porcelain.splitlines():
            if len(line) < 4:
                continue
            rel = line[3:].strip().strip('"').split(" -> ")[-1]
            if not rel or any(rel == p.rstrip("/") or rel.startswith(p) for p in AIRLOCK_IGNORE_PREFIXES):
                continue
            dirty.append(rel)
    base_head = prev_state.get("explore_base_head")
    now_head = _git_head(root, deadline=deadline) if base_head else None
    head_moved = bool(base_head and now_head and base_head != now_head)
    if not dirty and not head_moved:
        return None
    parts = []
    if dirty:
        shown = ", ".join(dirty[:4]) + (" (+{} more)".format(len(dirty) - 4) if len(dirty) > 4 else "")
        parts.append("{} modified/untracked file(s): {}".format(len(dirty), shown))
    if head_moved:
        parts.append("HEAD moved {} -> {}".format(base_head[:8], now_head[:8]))
    ep = prev_state.get("episode_id")
    ep_tag = " ({})".format(ep) if ep else ""
    return "Re-Entry Airlock{}: {}. Re-run cleanly under an approved plan before reporting.".format(
        ep_tag, "; ".join(parts)
    )


def _remove_if_exists(path):
    try:
        if os.path.isfile(path):
            os.remove(path)
            return True
    except OSError:
        pass
    return False


def _clear_session_files(root, session_id):
    if not session_id:
        return
    _remove_if_exists(session_mode_path(root, session_id))
    _remove_if_exists(os.path.join(root, STATE_DIR, "explore-grants", safe_session(session_id) + ".json"))
    goal_file = os.path.join(root, STATE_DIR, "goal", safe_session(session_id) + ".json")
    goal_rec = _read_json(goal_file)
    if isinstance(goal_rec, dict) and goal_rec.get("mode") != "gated":
        _remove_if_exists(goal_file)


def _write_mindful_override(root, target_path, scope, session_id=None, activated_by=None):
    record = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "mode": "mindful",
        "scope": scope,
        "session_id": None if scope == "repo" else session_id,
        "episode_id": None,
        "plan_scope": None,
        "safety_floor": "standard",
        "explore_base_head": None,
        "activated_at": time.time(),
        "activated_by": activated_by or ("mode mindful --repo" if scope == "repo" else "mode mindful"),
    }
    os.makedirs(_mode_dir(root), exist_ok=True)
    stateio.atomic(target_path, json.dumps(record, indent=2, sort_keys=True) + "\n")


def _append_explore_log(root, record):
    """Append an episode lifecycle marker to `.lucid-lab/explore.log` under a file lock.

    Never writes a `"command"` key (so `gate.new_explore_runs` skips markers) and never writes a schema token.
    """
    log_path = os.path.join(root, STATE_DIR, "explore.log")
    lock_path = os.path.join(root, STATE_DIR, "explore.log.lock")
    line = json.dumps(record, sort_keys=True) + "\n"
    try:
        with stateio.locked(lock_path):
            prefix = ""
            try:
                with open(log_path, "rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    if handle.tell():
                        handle.seek(-1, os.SEEK_END)
                        if handle.read(1) != b"\n":
                            prefix = "\n"
            except OSError:
                pass
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write(prefix + line)
    except (OSError, ValueError):
        pass


def set_mode(root, target_mode, session_id=None, repo=False, plan_scope=None, safety_floor="standard", activated_by=None, deadline=None):
    """Write or clear mode state and return (new_state, prev_state)."""
    prev = resolve(root, session_id)
    if target_mode == "explore":
        if safety_floor not in VALID_FLOORS:
            safety_floor = "standard"
        scope = "repo" if repo else "session"
        now = time.time()
        record = {
            "schema": SCHEMA,
            "schema_version": SCHEMA_VERSION,
            "mode": "explore",
            "scope": scope,
            "session_id": None if repo else session_id,
            "episode_id": _new_episode_id(),
            "plan_scope": plan_scope,
            "safety_floor": safety_floor,
            "explore_base_head": _git_head(root, deadline=deadline),
            "activated_at": now,
            "activated_by": activated_by or ("mode explore --repo" if repo else "mode explore"),
        }
        os.makedirs(_mode_dir(root), exist_ok=True)
        target_path = repo_mode_path(root) if repo else session_mode_path(root, session_id)
        stateio.atomic(target_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
        supersedes = (
            prev.get("mode") == "explore"
            and prev.get("episode_id")
            and ((repo and prev.get("source") == "repo") or (not repo and prev.get("source") == "session"))
        )
        if supersedes:
            _append_explore_log(
                root,
                {
                    "event": "episode_end",
                    "ts": now,
                    "episode_id": prev["episode_id"],
                    "session_id": session_id,
                },
            )
        _append_explore_log(
            root,
            {
                "event": "episode_start",
                "ts": record["activated_at"],
                "episode_id": record["episode_id"],
                "scope": scope,
                "session_id": session_id,
                "plan_scope": (plan_scope or {}).get("hash"),
            },
        )
        return resolve(root, session_id), prev

    # target_mode == "mindful":
    # - repo=False: protect concurrent sessions by NEVER unlinking repo.json or off.json;
    #   remove only session files, then write an explicit session "mindful" override if
    #   parent inheritance, worktree `_common_root`, repo.json, or off.json still forces explore.
    # - repo=True: unlink repo.json, off.json, and session files; if `_common_root` or parent
    #   inheritance still forces explore, write explicit repo (and if needed session) "mindful" override.
    if not repo:
        _clear_session_files(root, session_id)
        after = resolve(root, session_id)
        if after["mode"] == "explore" and session_id:
            _write_mindful_override(
                root,
                session_mode_path(root, session_id),
                "session",
                session_id=session_id,
                activated_by=activated_by,
            )
        new_state = resolve(root, session_id)
        if new_state["mode"] == "mindful" and prev.get("episode_id") and prev.get("source") == "session":
            _append_explore_log(
                root,
                {
                    "event": "episode_end",
                    "ts": time.time(),
                    "episode_id": prev["episode_id"],
                    "session_id": session_id,
                },
            )
        return new_state, prev

    _remove_if_exists(repo_mode_path(root))
    _remove_if_exists(os.path.join(root, STATE_DIR, "off.json"))
    _clear_session_files(root, session_id)
    after = resolve(root, session_id)
    if after["mode"] == "explore":
        _write_mindful_override(
            root,
            repo_mode_path(root),
            "repo",
            activated_by=activated_by,
        )
        if session_id and resolve(root, session_id)["mode"] == "explore":
            _write_mindful_override(
                root,
                session_mode_path(root, session_id),
                "session",
                session_id=session_id,
                activated_by=activated_by,
            )
    new_state = resolve(root, session_id)
    if new_state["mode"] == "mindful" and prev.get("episode_id") and prev.get("source") in ("session", "repo"):
        _append_explore_log(
            root,
            {
                "event": "episode_end",
                "ts": time.time(),
                "episode_id": prev["episode_id"],
                "session_id": session_id,
            },
        )
    return new_state, prev


def parse_command(prompt):
    """Parse a typed `mode ...` command. Returns (verb, opts, error_or_none) or (None, None, None)."""
    if not isinstance(prompt, str):
        return None, None, None
    match = MODE_CMD.match(prompt)
    if not match:
        return None, None, None
    verb = match.group(1).lower()
    raw_args = (match.group(2) or "").strip()
    tokens = raw_args.split() if raw_args else []

    if verb in ("status", "preview"):
        if tokens:
            return verb, {}, "lucid-lab: `mode {}` takes no arguments.".format(verb)
        return verb, {}, None

    if verb == "harness":
        if not tokens or (len(tokens) == 1 and tokens[0].lower() == "status"):
            return verb, {"read_only": True, "autonomy": None, "enforcement": None}, None
        valid_levels = ("default", "supervised", "airlock", "standard")
        valid_enfs = ("enforce", "shadow")
        if len(tokens) == 1:
            tok = tokens[0].lower()
            if tok in valid_levels:
                level = "default" if tok == "standard" else tok
                return verb, {"read_only": False, "autonomy": level, "enforcement": None}, None
            if tok in valid_enfs:
                return verb, {"read_only": False, "autonomy": None, "enforcement": tok}, None
            return verb, {}, (
                "lucid-lab: `{}` did not parse as a `mode harness` setting. "
                "Use `mode harness`, `mode harness status`, `mode harness <default|supervised|airlock>`, "
                "`mode harness <enforce|shadow>`, or `mode harness <level> <enforce|shadow>`."
            ).format(tokens[0])
        if len(tokens) == 2:
            t0, t1 = tokens[0].lower(), tokens[1].lower()
            if t0 in valid_levels and t1 in valid_enfs:
                level = "default" if t0 == "standard" else t0
                return verb, {"read_only": False, "autonomy": level, "enforcement": t1}, None
            return verb, {}, (
                "lucid-lab: `{}` did not parse as a `mode harness` setting. "
                "Use `mode harness <default|supervised|airlock> <enforce|shadow>`."
            ).format(" ".join(tokens))
        return verb, {}, (
            "lucid-lab: too many arguments for `mode harness`: {}. "
            "Use `mode harness`, `mode harness <default|supervised|airlock|enforce|shadow>`, "
            "or `mode harness <level> <enforce|shadow>`."
        ).format(" ".join(tokens))

    if verb == "mindful":
        unknown = [t for t in tokens if t.lower() not in ("--repo",)]
        if unknown:
            return verb, {}, (
                "lucid-lab: unknown option for `mode mindful`: {}. "
                "Use `mode mindful` or `mode mindful --repo`."
            ).format(" ".join(unknown))
        return verb, {"repo": any(t.lower() == "--repo" for t in tokens)}, None

    # verb == "explore"
    opts = {"repo": False, "plan_hash": None, "safety_floor": "standard"}
    for tok in tokens:
        low = tok.lower()
        if low == "--repo":
            opts["repo"] = True
        elif low in ("--unsafe", "--no-floor"):
            opts["safety_floor"] = "unsafe"
        elif HEX8.fullmatch(tok) and opts["plan_hash"] is None:
            opts["plan_hash"] = low
        else:
            return verb, opts, (
                "lucid-lab: `{}` did not parse as a `mode explore` option. "
                "Use `mode explore`, `mode explore <8-hex>`, `mode explore --repo`, or `mode explore --unsafe`."
            ).format(tok)
    if opts["repo"] and opts["plan_hash"]:
        return verb, opts, "lucid-lab: `mode explore` cannot combine `<plan hash>` with `--repo`."
    return verb, opts, None


def host_capabilities(host=None):
    key = (host or "").lower()
    if key in HOST_CAPABILITIES:
        return key, HOST_CAPABILITIES[key]
    return key or "generic", {
        "hooks": "standard",
        "enforced": ["plan gate", "state wall", "safety fuse", "write_scope", "step breakpoints", "loop guard", "companions"],
        "prompt_only": [
            "spawn envelope & cross-vendor judge (Antigravity-only)",
            "model routing (Antigravity-only)",
            "goal bridge (Antigravity-only)",
        ],
    }


def badge(state, config=None):
    """Single-line unambiguous badge for `where`, `SessionStart`, and `mode status`."""
    if not isinstance(state, dict) or state.get("mode") != "explore":
        preset = (config or {}).get("preset") if isinstance(config, dict) else None
        if preset:
            return "[MINDFUL · gated · preset={}]".format(preset)
        return "[MINDFUL · gated]"
    scope = state.get("scope") or "session"
    parts = ["EXPLORE ({})".format(scope), "ungated", "NOT REPORTABLE"]
    floor = "unsafe" if state.get("safety_floor") == "unsafe" else "2-rule fuse"
    parts.append("floor={}".format(floor))
    if state.get("plan_scope") and state["plan_scope"].get("hash"):
        parts.append("plan={}".format(state["plan_scope"]["hash"]))
    if state.get("episode_id"):
        parts.append("ep={}".format(state["episode_id"]))
    if state.get("source") == "parent_session":
        parts.append("inherited")
    elif state.get("source") == "legacy_off":
        parts.append("via gate off")
    elif state.get("source") == "legacy_explore":
        parts.append("via allow explore")
    return "[" + " · ".join(parts) + "]"


def session_banner(root, session_id=None, config=None, host=None):
    """Terse 1-line banner for SessionStart. Silent in default mindful mode to avoid session noise."""
    if not root:
        return None
    st = resolve(root, session_id)
    if st["mode"] != "explore":
        return None
    return "lucid-lab {}".format(badge(st, config))


def _format_preview_readonly(root, session_id=None, config=None, host=None):
    import harness
    text = harness.format_preview(root, session_id, config=config, host=host)
    if not _is_initialized(root) and "not initialized" not in text:
        lines = text.splitlines()
        if lines:
            lines.insert(1, "  gate:           not initialized (run /lucid-lab:init)")
            text = "\n".join(lines)
    return text


def format_status(root, session_id=None, config=None, host=None):
    import harness
    st = resolve(root, session_id)
    h_doc, h_err = harness.load_harness(root) if root else (harness.default_harness_doc(), None)
    host_name, caps = host_capabilities(host)
    initialized = _is_initialized(root)
    lines = [
        "lucid-lab mode: {}".format(badge(st, config)),
    ]
    if not initialized:
        lines.append("  gate:          not initialized (run /lucid-lab:init)")
    lines.extend([
        "  mode:          {}".format(st["mode"]),
        "  scope:         {} (source: {})".format(st["scope"], st["source"]),
        "  safety floor:  {}".format(
            "unsafe (approval-forgery wall only)" if st["safety_floor"] == "unsafe"
            else "standard (2-rule fuse: data/raw + non-exp force-push/hard-reset + runaway schedule)"
            if st["mode"] == "explore"
            else "full mindful guardrails"
        ),
        "  harness:       autonomy={} · enforcement={} · write_scope={}{}".format(
            h_doc["autonomy"],
            h_doc["enforcement"],
            h_doc["write_scope"]["mode"],
            " (warning: {})".format(h_err) if h_err else "",
        ),
    ])
    if st.get("warning"):
        lines.append("  warning:       {}".format(st["warning"]))
    if st.get("episode_id"):
        lines.append("  episode:       {}".format(st["episode_id"]))
    if st.get("plan_scope"):
        ps = st["plan_scope"]
        lines.append("  plan scope:    {} ({})".format(
            ps.get("hash"), ", ".join(ps.get("analysis_paths") or []) or "none"))
    if st.get("inherited_from"):
        lines.append("  inherited:     from parent session {}".format(st["inherited_from"]))
    lines.append("  host ({}): enforced [{}]{}".format(
        host_name,
        ", ".join(caps["enforced"]),
        "; prompt-only [{}]".format(", ".join(caps["prompt_only"])) if caps["prompt_only"] else "",
    ))
    if not initialized:
        lines.append("  next:          run `/lucid-lab:init` to enable the gate and mode switches.")
    elif st["mode"] == "explore":
        lines.append("  next:          type `mode mindful` (or `mode mindful --repo`) to return to gated mode.")
    else:
        lines.append(
            "  switch:        type `mode explore` (session), `mode explore <hash>` (detour), "
            "`mode explore --repo`, or `mode harness <default|supervised|airlock|enforce|shadow>`."
        )
    return "\n".join(lines)


def apply_command(root, prompt, session_id=None, config=None, host=None, deadline=None):
    """Handle a typed `mode ...` command inside UserPromptSubmit / PreInvocation."""
    verb, opts, err = parse_command(prompt)
    if verb is None:
        return None
    if err:
        return {
            "systemMessage": err,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": err},
        }
    if verb == "status":
        return {"decision": "block", "reason": format_status(root, session_id, config=config, host=host)}
    if verb == "preview" or (verb == "harness" and opts.get("read_only")):
        return {"decision": "block", "reason": _format_preview_readonly(root, session_id, config=config, host=host)}

    if not _is_initialized(root):
        return {
            "decision": "block",
            "reason": (
                "lucid-lab: gate is not initialized in this repository (no .lucid-lab/gate.json). "
                "Run `/lucid-lab:init` before switching modes or harness settings "
                "(`mode status`, `mode preview`, and `mode harness` work read-only)."
            ),
        }

    if verb == "harness":
        import harness
        new_doc, prev_doc = harness.set_harness(
            root,
            autonomy=opts.get("autonomy"),
            enforcement=opts.get("enforcement"),
        )
        ws = new_doc["write_scope"]
        sp = new_doc["spawns"]
        msg = (
            "lucid-lab harness updated: autonomy={} (was {}) · enforcement={} (was {}) · "
            "write_scope={} · inject_preamble={} · cross_vendor_judge={}. "
            "Type `mode preview` for the full flight plan."
        ).format(
            new_doc["autonomy"],
            prev_doc["autonomy"],
            new_doc["enforcement"],
            prev_doc["enforcement"],
            ws["mode"],
            "on" if sp["inject_preamble"] else "off",
            "on" if sp["require_cross_vendor_judge"] else "off",
        )
        parent_model, _src = harness.resolve_parent_model(root, new_doc)
        if sp["require_cross_vendor_judge"] and not harness.vendor_family(parent_model):
            msg += (
                "\nWARNING: parent_model unset — judge spawns require explicit cross-vendor model "
                "(set parent_model in .lucid-lab/harness.json or LL_PARENT_MODEL)."
            )
        return {
            "systemMessage": msg,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": msg},
        }

    if verb == "explore":
        plan_scope = None
        if opts.get("plan_hash"):
            import gate
            cfg = config if isinstance(config, dict) else gate.load_config(root)
            plan_scope, problem = gate.make_explore_scope(root, cfg, session_id, opts["plan_hash"])
            if problem:
                return {
                    "systemMessage": problem,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": problem},
                }
        new_st, _prev = set_mode(
            root,
            "explore",
            session_id=session_id,
            repo=bool(opts.get("repo")),
            plan_scope=plan_scope,
            safety_floor=opts.get("safety_floor") or "standard",
            activated_by=prompt.strip(),
            deadline=deadline,
        )
        scope_desc = (
            "this repository (all sessions without a session override)" if opts.get("repo")
            else "this session (scoped detour under plan {})".format(plan_scope["hash"]) if plan_scope
            else "this session (auto-returns to mindful on new sessions)"
        )
        floor_desc = (
            "unsafe — only the `.lucid-lab/` approval-forgery wall stays on"
            if new_st["safety_floor"] == "unsafe"
            else "2-rule catastrophic fuse (`data/raw/`, non-`exp/` force-push/hard-reset, runaway daemon)"
        )
        msg = (
            "lucid-lab {}: free exploration enabled for {}. "
            "No approval cards, no `LUCID_LAB_EXPLORE=1` prefix, no linter/companion/Stop blocks; "
            "editing swarms and `exp/*` resets are ungated. Safety floor: {}. "
            "Runs are silently logged as NOT REPORTABLE. Type `mode mindful` to return."
        ).format(badge(new_st, config), scope_desc, floor_desc)
        agent_ctx = (
            msg
            + "\nExplore contract: (1) Run fast pilot experiments/tests for empirical evidence whenever existing knowledge "
            "cannot definitively settle a choice; (2) record every impactful decision, pilot result, improvisation, or "
            "departure from prior agreements via `hooks/ll decide --mode explore --episode {}` (add `--pilot`, "
            "`--improvised`, or `--drift-from <ref>` as appropriate; never drift silently); (3) prioritize finishing the "
            "task end-to-end, then surface all recorded decisions and improvisations at the end for user feedback. "
            "Use `/lucid-lab:explore` to auto-route prototype, hillclimb, arena, or open-ended campaigns."
        ).format(new_st.get("episode_id") or "session")
        return {
            "systemMessage": msg,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": agent_ctx},
        }

    # verb == "mindful"
    new_st, prev_st = set_mode(
        root, "mindful", session_id=session_id, repo=bool(opts.get("repo")),
        activated_by=prompt.strip(), deadline=deadline,
    )
    if new_st["mode"] == "explore":
        msg = (
            "lucid-lab {}: repo-wide explore is still active (no session ID to scope a per-session override). "
            "Type `mode mindful --repo` to return the whole repository to mindful mode."
        ).format(badge(new_st, config))
        return {
            "systemMessage": msg,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": msg},
        }
    airlock = reentry_airlock(root, prev_st, deadline=deadline)
    msg = "lucid-lab {}: mindful harness active. Gated runs require an approved plan again.".format(badge(new_st, config))
    if not opts.get("repo") and prev_st.get("source") in ("repo", "legacy_off"):
        msg += " (Session override only; other sessions remain in repo-wide explore until `mode mindful --repo`.)"
    if airlock:
        msg += "\n" + airlock
    agent_ctx = (
        msg
        + "\nMindful contract: never make impactful decisions or drift from prior agreements silently; record impactful "
        "choices, runtime improvisations (`--improvised`), or departures (`--drift-from <ref>`) via `hooks/ll decide`; "
        "prioritize finishing within the approved plan and surface every recorded decision and improvisation at the end "
        "for feedback."
    )
    return {
        "systemMessage": msg,
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": agent_ctx},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inspect active lucid-lab mode (mindful or explore).")
    parser.add_argument("action", nargs="?", default="status", help="Action: status or preview (read-only)")
    parser.add_argument("extra", nargs="*", help=argparse.SUPPRESS)
    parser.add_argument("--repo", default=None, help="Repository root containing .lucid-lab/gate.json")
    parser.add_argument("--session", default=None, help="Session or conversation ID")
    parser.add_argument("--host", default=None, help="Host name (antigravity, claude, codex, opencode)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parsed = parser.parse_args(argv)

    action = (parsed.action or "status").lower()
    if action not in ("status", "preview") or parsed.extra:
        sys.stderr.write(
            "lucid-lab mode: switching modes or harness settings from a shell command is refused "
            "(consent integrity). Type `mode explore`, `mode mindful`, or "
            "`mode harness <default|supervised|airlock|enforce|shadow>` directly in chat.\n"
        )
        return 2

    import runtime
    cwd = runtime.safe_cwd()
    root = parsed.repo or runtime.find_gate_root(cwd) or runtime.find_project_root(cwd) or cwd
    sid = parsed.session or runtime.resolve_session_id()
    st = resolve(root, sid, cwd)
    host_name, caps = host_capabilities(parsed.host)
    if parsed.json:
        import harness
        h_doc, _h_err = harness.load_harness(root)
        out = dict(
            st,
            schema=SCHEMA,
            schema_version=SCHEMA_VERSION,
            initialized=_is_initialized(root),
            host=host_name,
            capabilities=caps,
            harness=h_doc,
        )
        print(json.dumps(out, indent=2, sort_keys=True))
    elif action == "preview":
        cfg = _read_json(os.path.join(root, STATE_DIR, "gate.json"), {})
        print(_format_preview_readonly(root, sid, config=cfg if isinstance(cfg, dict) else None, host=parsed.host))
    else:
        cfg = _read_json(os.path.join(root, STATE_DIR, "gate.json"), {})
        print(format_status(root, sid, config=cfg if isinstance(cfg, dict) else None, host=parsed.host))
    return 0


if __name__ == "__main__":
    sys.exit(main())
