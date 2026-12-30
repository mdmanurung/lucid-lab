#!/usr/bin/env python3
"""Mindful Harness Flight Controller (`.lucid-lab/harness.json`, `lucid-lab.harness.v1`).

Provides 3 named Mindful autonomy levels (`default`, `supervised`, `airlock`,
with legacy `profile: "standard"` alias) plus `enforcement: "shadow" | "enforce"`
calibration mode without adding keys to the frozen 25-key `.lucid-lab/gate.json`:
  - All-4-host `write_scope` allowlist (`off` | `analysis` | `plan` | `custom`)
  - Subagent flight envelope (`max_workers_per_turn`, `max_total_spawns`, `max_depth`,
    hook-enforced worker contract preamble injection via `overwrite`, fail-closed
    cross-vendor judge lock across `swarm`, `invoke_subagent`, `run_workflow`)
  - Plan-declared step breakpoints (`breakpoints.between_steps`)
  - Deterministic preflight preview (`mode preview` / `ll mode preview`), safe pre-`init`

Stdlib only; Python 3.12+. Fails open cleanly when `.lucid-lab/harness.json` is absent.
"""

import copy
import fnmatch
import json
import os
import re
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SCHEMA = "lucid-lab.harness.v1"
SCHEMA_VERSION = 1
STATE_DIR = ".lucid-lab"
FILENAME = "harness.json"
RESERVATIONS_FILENAME = "spawn-reservations.jsonl"
SPAWN_RESERVATION_TTL = 60.0
VALID_AUTONOMY = ("default", "supervised", "airlock")
AUTONOMY_ALIASES = {"standard": "default"}
VALID_PROFILES = ("standard", "supervised", "airlock")
VALID_ENFORCEMENTS = ("enforce", "shadow")
VALID_WRITE_MODES = ("off", "analysis", "plan", "custom")
PARENT_MODEL_ENVS = ("LL_PARENT_MODEL", "ANTIGRAVITY_MODEL", "CLAUDE_MODEL", "ANTHROPIC_MODEL", "OPENAI_MODEL")
JUDGE_ROLE_RE = re.compile(
    r"(?:^|[-_\s])(judge|reviewer|verifier|critic|eval\w*|interrogat\w*|auditor|adversar\w*)(?:$|[-_\s])",
    re.I,
)
PATCH_TARGET_RE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+?)\s*$", re.M)
PREAMBLE_MARKER = "[MINDFUL HARNESS"
ALWAYS_EXEMPT_GLOBS = (
    "HANDOFF.md",
    "logs/decisions.tsv",
    "*/logs/decisions.tsv",
    "*/*/logs/decisions.tsv",
    ".lucid-lab-artifacts/**",
    ".lucid-lab-artifacts/*",
    ".living/**",
    ".living/*",
    "plans/**",
    "*/plans/**",
    "*/*/plans/**",
    "_explore/**",
    "_explore/*",
    "todo/**",
    "todo/*",
    "labbook/**",
    "labbook/*",
)
SUPERVISED_TEST_GLOBS = (
    "tests/**",
    "*/tests/**",
    "*/*/tests/**",
)
EDIT_TOOLS = (
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "write",
    "edit",
)
PATCH_TOOLS = ("apply_patch", "patch")

AUTONOMY_LEVELS = {
    "default": {
        "write_scope": {"mode": "off", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": None,
            "max_total_spawns": None,
            "max_depth": None,
            "inject_preamble": False,
            "worker_rules_file": None,
            "require_cross_vendor_judge": False,
        },
        "breakpoints": {"between_steps": []},
    },
    "supervised": {
        "write_scope": {"mode": "analysis", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": 6,
            "max_total_spawns": None,
            "max_depth": 1,
            "inject_preamble": True,
            "worker_rules_file": None,
            "require_cross_vendor_judge": True,
        },
        "breakpoints": {"between_steps": []},
    },
    "airlock": {
        "write_scope": {"mode": "plan", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": 4,
            "max_total_spawns": 12,
            "max_depth": 1,
            "inject_preamble": True,
            "worker_rules_file": None,
            "require_cross_vendor_judge": True,
        },
        "breakpoints": {"between_steps": []},
    },
}

PROFILES = {
    "default": AUTONOMY_LEVELS["default"],
    "standard": AUTONOMY_LEVELS["default"],
    "supervised": AUTONOMY_LEVELS["supervised"],
    "airlock": AUTONOMY_LEVELS["airlock"],
}


def harness_path(root):
    return os.path.join(root, STATE_DIR, FILENAME)


def _normalize_autonomy(value):
    if not isinstance(value, str):
        return None
    norm = AUTONOMY_ALIASES.get(value, value)
    return norm if norm in VALID_AUTONOMY else None


def default_harness_doc(autonomy="default", profile=None):
    raw = profile if profile is not None else autonomy
    level = _normalize_autonomy(raw) or "default"
    base = copy.deepcopy(AUTONOMY_LEVELS[level])
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "autonomy": level,
        "profile": "standard" if level == "default" else level,
        "enforcement": "enforce",
        "parent_model": None,
        "write_scope": base["write_scope"],
        "spawns": base["spawns"],
        "breakpoints": base["breakpoints"],
    }


def load_harness(root):
    """Return (harness_doc, error_or_none). Missing or invalid files fail open cleanly."""
    if not root:
        return default_harness_doc(), None
    path = harness_path(root)
    if not os.path.isfile(path) or os.path.islink(path):
        return default_harness_doc(), None
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        return default_harness_doc(), "could not read {}: {}".format(FILENAME, exc)
    if not isinstance(raw, dict):
        return default_harness_doc(), "{} must be a JSON object".format(FILENAME)

    errors = []
    if "autonomy" in raw and raw.get("autonomy") is not None:
        raw_level = raw.get("autonomy")
        level_key = "autonomy"
    elif "profile" in raw and raw.get("profile") is not None:
        raw_level = raw.get("profile")
        level_key = "profile"
    else:
        raw_level = "default"
        level_key = "autonomy"

    level = _normalize_autonomy(raw_level)
    if level is None:
        errors.append("invalid {} {!r}".format(level_key, raw_level))
        level = "default"
    doc = default_harness_doc(level)

    raw_enf = raw.get("enforcement")
    if raw_enf is not None:
        if raw_enf in VALID_ENFORCEMENTS:
            doc["enforcement"] = raw_enf
        else:
            errors.append("invalid enforcement {!r}".format(raw_enf))

    if isinstance(raw.get("parent_model"), str) and raw["parent_model"].strip():
        doc["parent_model"] = raw["parent_model"].strip()

    ws = raw.get("write_scope")
    if isinstance(ws, dict):
        if ws.get("mode") in VALID_WRITE_MODES:
            doc["write_scope"]["mode"] = ws["mode"]
        elif ws.get("mode") is not None:
            errors.append("invalid write_scope.mode {!r}".format(ws.get("mode")))
        for k in ("allow_globs", "deny_globs"):
            if isinstance(ws.get(k), list):
                doc["write_scope"][k] = [str(x) for x in ws[k] if isinstance(x, str) and x.strip()]
    elif ws is not None:
        errors.append("write_scope must be an object")

    sp = raw.get("spawns")
    if isinstance(sp, dict):
        for k in ("max_workers_per_turn", "max_total_spawns", "max_depth"):
            val = sp.get(k)
            if val is None or (isinstance(val, int) and not isinstance(val, bool) and val >= 0):
                if k in sp:
                    doc["spawns"][k] = val
            else:
                errors.append("invalid spawns.{}".format(k))
        for k in ("inject_preamble", "require_cross_vendor_judge"):
            if k in sp:
                if isinstance(sp[k], bool):
                    doc["spawns"][k] = sp[k]
                else:
                    errors.append("spawns.{} must be boolean".format(k))
        if isinstance(sp.get("worker_rules_file"), str) and sp["worker_rules_file"].strip():
            doc["spawns"]["worker_rules_file"] = sp["worker_rules_file"].strip()
    elif sp is not None:
        errors.append("spawns must be an object")

    bp = raw.get("breakpoints")
    if isinstance(bp, dict) and isinstance(bp.get("between_steps"), list):
        doc["breakpoints"]["between_steps"] = [str(x).strip() for x in bp["between_steps"] if isinstance(x, str) and x.strip()]
    elif bp is not None and not isinstance(bp, dict):
        errors.append("breakpoints must be an object")

    return doc, "; ".join(errors) if errors else None


def set_harness(root, autonomy=None, enforcement=None):
    """Update `.lucid-lab/harness.json` atomically and return `(new_doc, prev_doc)`.

    Normalizes legacy `"standard"` -> `"default"`. Validates `autonomy` and
    `enforcement`. When `autonomy` changes, applies `PROFILES[autonomy]` defaults
    for `write_scope`/`spawns` while preserving user-set `parent_model` and
    `breakpoints.between_steps`.
    """
    if not root:
        raise ValueError("root is required")
    if autonomy is None and enforcement is None:
        raise ValueError("at least one of autonomy or enforcement must be provided")

    norm_autonomy = None
    if autonomy is not None:
        raw_a = autonomy.strip().lower() if isinstance(autonomy, str) else autonomy
        norm_autonomy = _normalize_autonomy(raw_a)
        if norm_autonomy is None:
            raise ValueError(
                "invalid autonomy {!r}; expected one of: default, supervised, airlock".format(autonomy)
            )

    norm_enf = None
    if enforcement is not None:
        raw_e = enforcement.strip().lower() if isinstance(enforcement, str) else enforcement
        if not isinstance(raw_e, str) or raw_e not in VALID_ENFORCEMENTS:
            raise ValueError(
                "invalid enforcement {!r}; expected one of: enforce, shadow".format(enforcement)
            )
        norm_enf = raw_e

    prev_doc, _err = load_harness(root)
    new_doc = copy.deepcopy(prev_doc)

    if norm_autonomy is not None:
        if norm_autonomy != prev_doc["autonomy"]:
            defaults = copy.deepcopy(PROFILES[norm_autonomy])
            new_doc["write_scope"] = defaults["write_scope"]
            new_doc["spawns"] = defaults["spawns"]
        new_doc["autonomy"] = norm_autonomy
        new_doc["profile"] = "standard" if norm_autonomy == "default" else norm_autonomy

    if norm_enf is not None:
        new_doc["enforcement"] = norm_enf

    new_doc["schema"] = SCHEMA
    new_doc["schema_version"] = SCHEMA_VERSION

    disk_doc = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "autonomy": new_doc["autonomy"],
        "enforcement": new_doc["enforcement"],
        "parent_model": new_doc.get("parent_model"),
        "write_scope": new_doc["write_scope"],
        "spawns": new_doc["spawns"],
        "breakpoints": new_doc["breakpoints"],
    }
    import stateio
    path = harness_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stateio.atomic(path, json.dumps(disk_doc, indent=2, sort_keys=True) + "\n")
    return new_doc, prev_doc


def vendor_family(model_name):
    """Infer model vendor family from slug/display name for cross-vendor judge enforcement."""
    if not isinstance(model_name, str) or not model_name.strip():
        return None
    low = model_name.strip().lower()
    if any(tok in low for tok in ("gemini", "neon", "helium", "carbon", "hydrogen", "argon", "flash")):
        return "google"
    if any(tok in low for tok in ("claude", "opus", "sonnet", "haiku")):
        return "anthropic"
    if any(tok in low for tok in ("gpt", "codex", "openai", "fable")) or re.match(r"^o[134](?:\b|-)", low):
        return "openai"
    return None


def resolve_parent_model(root, doc=None):
    """Resolve parent model from harness.json -> env -> models.json default_model. Returns (model, source)."""
    if doc is None and root:
        doc, _err = load_harness(root)
    if isinstance(doc, dict) and isinstance(doc.get("parent_model"), str) and doc["parent_model"].strip():
        return doc["parent_model"].strip(), "harness.json"
    for key in PARENT_MODEL_ENVS:
        val = os.environ.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip(), "env:" + key
    if root:
        mpath = os.path.join(root, STATE_DIR, "models.json")
        if os.path.isfile(mpath) and not os.path.islink(mpath):
            try:
                with open(mpath, encoding="utf-8") as handle:
                    raw = json.load(handle)
                if isinstance(raw, dict):
                    dm = raw.get("default_model")
                    if isinstance(dm, str) and dm.strip():
                        return dm.strip(), "models.json"
            except (OSError, ValueError):
                pass
    return None, None


def _norm_glob_str(text):
    s = text.replace(os.sep, "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _realpath_pattern(pattern):
    """Resolve symlinks in the static directory prefix of an absolute glob pattern."""
    if not os.path.isabs(pattern):
        return pattern
    pat = pattern.replace(os.sep, "/")
    wildcard_idx = len(pat)
    for ch in ("*", "?", "["):
        idx = pat.find(ch)
        if idx >= 0 and idx < wildcard_idx:
            wildcard_idx = idx
    if wildcard_idx == len(pat):
        return os.path.realpath(pat).replace(os.sep, "/")
    slash_idx = pat.rfind("/", 0, wildcard_idx)
    if slash_idx <= 0:
        return pat
    static_prefix = pat[:slash_idx]
    suffix = pat[slash_idx:]
    return os.path.realpath(static_prefix).replace(os.sep, "/") + suffix


def _glob_match(rel_path, pattern):
    rel = _norm_glob_str(rel_path)
    pat = _norm_glob_str(pattern)
    if pat.endswith("/**"):
        prefix = pat[:-3].rstrip("/")
        if not any(ch in prefix for ch in ("*", "?", "[")):
            return rel == prefix or rel.startswith(prefix + "/")
        wild = prefix.replace("**", "*")
        return fnmatch.fnmatch(rel, wild) or fnmatch.fnmatch(rel, wild + "/*")
    if pat.endswith("/"):
        prefix = pat.rstrip("/")
        if not any(ch in prefix for ch in ("*", "?", "[")):
            return rel == prefix or rel.startswith(prefix + "/")
        wild = prefix.replace("**", "*")
        return fnmatch.fnmatch(rel, wild) or fnmatch.fnmatch(rel, wild + "/*")
    return fnmatch.fnmatch(rel, pat.replace("**", "*"))


def _is_exempt(rel_path):
    return any(_glob_match(rel_path, pat) for pat in ALWAYS_EXEMPT_GLOBS)


def _edit_targets_from_event(event):
    raw_tool = event.get("tool_name") or ""
    tool = raw_tool.split("__")[-1].split(".")[-1] if isinstance(raw_tool, str) else ""
    ti = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if tool in EDIT_TOOLS:
        for key in ("file_path", "filePath", "notebook_path", "Path", "TargetFile", "path"):
            target = ti.get(key)
            if isinstance(target, str) and target.strip():
                return [target]
        return []
    if tool in PATCH_TOOLS:
        found = []
        for key in ("command", "patchText", "patch", "Patch", "content", "input"):
            cmd = ti.get(key)
            if isinstance(cmd, str) and cmd:
                for hit in PATCH_TARGET_RE.findall(cmd):
                    if hit not in found:
                        found.append(hit)
        return found
    return []


def _plan_and_focus_globs(root, session_id, ws_mode):
    import gate
    globs = []
    try:
        cfg = gate.load_config(root)
        approvals = gate.active_approvals(root, cfg, session_id=session_id if session_id else None) or []
        for rec in approvals:
            paths, _cmds = gate.plan_grants(root, rec.get("plan", ""), cfg)
            for p in paths:
                globs.append(p)
                if ws_mode == "analysis":
                    parts = p.split("/")
                    if len(parts) >= 2:
                        globs.append("/".join(parts[:2]) + "/**")
                else:
                    if not os.path.splitext(p)[1]:
                        globs.append(p.rstrip("/") + "/**")
    except Exception:
        pass
    if ws_mode == "analysis" and session_id:
        try:
            import focus
            ep = focus.open_episode(focus.read(root, session_id))
            if ep and ep.get("analysis_path"):
                globs.append(ep["analysis_path"].rstrip("/") + "/**")
        except Exception:
            pass
    return globs


def _pinned_protected_paths(root, session_id, include_execution=True):
    """Collect realpaths and repo-relative POSIX paths of pinned validation/execution files and frozen evaluators."""
    protected = set()
    if not root:
        return protected
    real_root = os.path.realpath(root)

    def _add(raw_path, base=root):
        if not isinstance(raw_path, str) or not raw_path.strip():
            return
        full = os.path.realpath(raw_path if os.path.isabs(raw_path) else os.path.join(base, raw_path))
        protected.add(full)
        if full == real_root or full.startswith(real_root + os.sep):
            protected.add(os.path.relpath(full, real_root).replace(os.sep, "/"))

    try:
        import gate
        cfg = gate.load_config(root)
        approvals = gate.active_approvals(root, cfg, session_id=session_id if session_id else None) or []
        for rec in approvals:
            if not isinstance(rec, dict):
                continue
            val = rec.get("validation")
            if isinstance(val, dict):
                for chk in val.get("checks") or []:
                    if not isinstance(chk, dict):
                        continue
                    for p in (chk.get("files") or {}).keys():
                        _add(p)
                    for p in chk.get("test_paths") or []:
                        _add(p)
                    for tok in chk.get("invocation") or []:
                        if isinstance(tok, str) and tok and not tok.startswith("-"):
                            if "/" in tok or os.path.splitext(tok)[1]:
                                cand = os.path.realpath(tok if os.path.isabs(tok) else os.path.join(root, tok))
                                if cand.startswith(real_root + os.sep):
                                    _add(tok)
            if include_execution:
                exe = rec.get("execution")
                if isinstance(exe, dict):
                    for step in exe.get("steps") or []:
                        if not isinstance(step, dict):
                            continue
                        step_cwd = step.get("cwd") or "."
                        base_dir = os.path.join(root, step_cwd) if not os.path.isabs(step_cwd) else step_cwd
                        for tok in step.get("argv") or []:
                            if isinstance(tok, str) and tok and not tok.startswith("-"):
                                if "/" in tok or os.path.splitext(tok)[1]:
                                    cand = os.path.realpath(tok if os.path.isabs(tok) else os.path.join(base_dir, tok))
                                    if cand.startswith(real_root + os.sep):
                                        _add(cand)
    except Exception:
        pass

    try:
        import loop_guard
        trees, module = loop_guard.trees_of(root)
        for analysis, tree in trees:
            for ev_path in module.evaluator_files(tree, analysis):
                _add(ev_path)
    except Exception:
        pass

    return protected


def check_write_scope(root, event, session_id=None):
    """All-4-host PreToolUse write-scope guard for Mindful mode. Returns reply dict or None."""
    if not root or not isinstance(event, dict):
        return None
    import mode as mode_mod
    sid = session_id or event.get("session_id")
    cwd = event.get("cwd") or root
    if mode_mod.is_ungated(root, sid, cwd):
        return None
    doc, _err = load_harness(root)
    ws = doc["write_scope"]
    if ws["mode"] == "off" and not ws["deny_globs"]:
        return None
    targets = _edit_targets_from_event(event)
    if not targets:
        return None

    real_root = os.path.realpath(root)
    allow_globs = list(ws["allow_globs"])
    if ws["mode"] in ("analysis", "plan"):
        allow_globs.extend(_plan_and_focus_globs(root, sid, ws["mode"]))

    abs_allows = [p for p in ws["allow_globs"] if os.path.isabs(p)]
    abs_denies = [p for p in ws["deny_globs"] if os.path.isabs(p)]
    protected_all = None
    protected_val = None

    violations = []
    for raw in targets:
        full = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
        if not (full == real_root or full.startswith(real_root + os.sep)):
            if any(_glob_match(full, pat) or _glob_match(full, _realpath_pattern(pat)) for pat in abs_denies):
                violations.append("{} matches harness deny_globs".format(raw))
                continue
            if ws["mode"] != "off":
                allowed_outside = any(
                    _glob_match(full, pat) or _glob_match(full, _realpath_pattern(pat))
                    for pat in abs_allows
                )
                if not allowed_outside:
                    violations.append("{} is outside repository root".format(raw))
            continue

        rel = os.path.relpath(full, real_root).replace(os.sep, "/")
        if rel.startswith(".lucid-lab/") or rel == ".lucid-lab" or _is_exempt(rel):
            continue
        if any(_glob_match(rel, pat) for pat in ws["deny_globs"]):
            violations.append("{} matches harness deny_globs".format(rel))
            continue
        if ws["mode"] != "off":
            is_test_path = any(_glob_match(rel, pat) for pat in SUPERVISED_TEST_GLOBS)
            if doc["autonomy"] == "supervised" and ws["mode"] == "analysis" and is_test_path:
                if protected_all is None:
                    protected_all = _pinned_protected_paths(root, sid, include_execution=True)
                if full in protected_all or rel in protected_all:
                    violations.append("{} is a pinned protected test/evaluator file".format(rel))
                continue
            if doc["autonomy"] == "airlock":
                if protected_val is None:
                    protected_val = _pinned_protected_paths(root, sid, include_execution=False)
                if full in protected_val or rel in protected_val:
                    violations.append("{} is a pinned protected test/evaluator file".format(rel))
                    continue
            if not allow_globs or not any(_glob_match(rel, pat) for pat in allow_globs):
                violations.append("{} is outside Mindful write_scope (mode={})".format(rel, ws["mode"]))

    if not violations:
        return None
    reason = (
        "lucid-lab harness (autonomy={}): {}; adjust `.lucid-lab/harness.json` or approve a plan covering this path."
    ).format(doc["autonomy"], "; ".join(violations))
    if doc["enforcement"] == "shadow":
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


def _read_jsonl_tail(path, max_bytes=512 * 1024):
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    rows = []
    try:
        with open(path, "rb") as handle:
            length = handle.seek(0, 2)
            offset = max(0, length - max_bytes)
            handle.seek(offset)
            if offset:
                handle.readline()
            raw = handle.read(max_bytes)
        for line in raw.splitlines():
            try:
                obj = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(obj, dict):
                rows.append(obj)
    except OSError:
        return []
    return rows


def _spawns_rows(gate_root):
    """Read spawns.jsonl across gate_root and git worktree common root, deduplicated."""
    if not gate_root:
        return []
    import mode as mode_mod
    roots = [gate_root]
    common = mode_mod._common_root(gate_root)
    if common and os.path.realpath(common) != os.path.realpath(gate_root):
        roots.append(common)

    seen = set()
    rows = []
    for base in roots:
        path = os.path.join(base, STATE_DIR, "spawns.jsonl")
        for obj in _read_jsonl_tail(path):
            key = (obj.get("parent_conversation_id"), obj.get("call_id"), obj.get("ts"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(obj)
    return rows


def _reservation_root(gate_root):
    import mode as mode_mod
    common = mode_mod._common_root(gate_root)
    return common or gate_root


def _read_active_reservations(res_path, committed_rows, now):
    """Load non-expired reservations not yet superseded by a matching call_id in spawns.jsonl."""
    committed_calls = set()
    for row in committed_rows:
        cid = row.get("call_id")
        pcid = row.get("parent_conversation_id")
        if isinstance(cid, str) and cid:
            committed_calls.add((str(pcid or "").lower(), cid))
    active = []
    for rec in _read_jsonl_tail(res_path, max_bytes=256 * 1024):
        ts = rec.get("ts")
        if not isinstance(ts, (int, float)) or (now - ts) > SPAWN_RESERVATION_TTL:
            continue
        cid = rec.get("call_id")
        pcid = str(rec.get("parent_conversation_id") or "").lower()
        if isinstance(cid, str) and cid and (pcid, cid) in committed_calls:
            continue
        active.append(rec)
    return active


def _write_reservations(res_path, rows):
    import stateio
    os.makedirs(os.path.dirname(res_path), exist_ok=True)
    body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    try:
        stateio.atomic(res_path, body)
    except OSError:
        pass


def _session_spawn_depth(rows, session_id):
    if not session_id:
        return 0
    depth = 0
    cur = str(session_id).lower()
    seen = {cur}
    while depth < 5:
        parent = None
        for row in reversed(rows):
            children = row.get("child_conversation_ids") or []
            if any(isinstance(c, str) and c.lower() == cur for c in children):
                cand = row.get("parent_conversation_id")
                if isinstance(cand, str) and cand and cand.lower() not in seen:
                    parent = cand.lower()
                    break
        if not parent:
            break
        depth += 1
        seen.add(parent)
        cur = parent
    return depth


def _worker_count_requested(tool_name, args, workflow_agents=None):
    if tool_name == "swarm":
        if args.get("action") != "add":
            return 0
        tasks = args.get("tasks")
        if isinstance(tasks, list) and tasks:
            return len(tasks)
        count = args.get("n")
        if isinstance(count, int) and not isinstance(count, bool) and count > 1:
            return count
        return 1
    if tool_name == "invoke_subagent":
        return 1
    if tool_name == "run_workflow":
        if isinstance(workflow_agents, list):
            return len(workflow_agents)
        return 0
    return 0


def _active_plan_hash(root, session_id):
    if not root or not os.path.isfile(os.path.join(root, STATE_DIR, "gate.json")):
        return None
    try:
        import gate
        cfg = gate.load_config(root)
        active = gate.active_approvals(root, cfg, session_id=session_id if session_id else None) or []
        if active and isinstance(active[-1], dict):
            return active[-1].get("hash")
    except Exception:
        pass
    return None


def build_worker_preamble(root, doc, session_id=None):
    plan_hash = _active_plan_hash(root, session_id) or "none"
    parts = [
        "[MINDFUL HARNESS · autonomy={} · plan={} · write_scope={}]".format(
            doc["autonomy"], plan_hash, doc["write_scope"]["mode"]
        ),
        "Record impactful decisions, improvisations, or departures from prior agreements via `hooks/ll decide` "
        "(never drift silently); finish cleanly and surface every decision for feedback at the end.",
    ]
    rules_file = doc["spawns"].get("worker_rules_file")
    if rules_file:
        parts.append("Read `{}` before anything else.".format(rules_file))
    return " ".join(parts) + "\n\n"


def _check_cross_vendor_model(role_text, child_model, parent_model, child_model_resolved=True):
    """Fail-closed cross-vendor judge verification. Returns violation string or None."""
    parent_v = vendor_family(parent_model)
    if not parent_v:
        return (
            "cannot verify cross-vendor judge for {!r}: parent_model is unresolved "
            "(set parent_model in .lucid-lab/harness.json, LL_PARENT_MODEL, or models.json default_model)"
        ).format(role_text)
    if not child_model_resolved:
        return (
            "cannot verify cross-vendor judge for {!r}: child model is dynamic or hidden behind **kwargs; "
            "specify an explicit cross-vendor model"
        ).format(role_text)
    if not isinstance(child_model, str) or not child_model.strip() or child_model.strip().lower() == "inherit":
        return (
            "judge/reviewer role {!r} omitted model (inherits parent vendor {}); "
            "specify an explicit cross-vendor model"
        ).format(role_text, parent_v)
    child_v = vendor_family(child_model)
    if not child_v:
        return (
            "judge/reviewer role {!r} model {!r} has unrecognized vendor family; "
            "specify an explicit cross-vendor model"
        ).format(role_text, child_model)
    if parent_v == child_v:
        return (
            "judge/reviewer role {!r} model {!r} ({}) matches parent vendor ({}); "
            "pick a cross-vendor model"
        ).format(role_text, child_model, child_v, parent_v)
    return None


def _active_judge_workers(rows, session_id=None):
    active_names = []
    killed = set()
    sid_low = str(session_id).lower() if session_id else None
    for row in rows:
        if row.get("tool") != "swarm":
            continue
        if sid_low:
            pcid = row.get("parent_conversation_id")
            if isinstance(pcid, str) and pcid and pcid.lower() != sid_low:
                continue
        wnames = row.get("worker_names") if isinstance(row.get("worker_names"), list) else []
        action = row.get("action")
        if action == "kill":
            killed.update(wnames)
        elif action == "add":
            for wn in wnames:
                if wn not in active_names:
                    active_names.append(wn)
    return [wn for wn in active_names if wn not in killed and JUDGE_ROLE_RE.search(wn)]


def _committed_spawn_total(rows, session_id):
    if not session_id:
        return 0
    sid_low = str(session_id).lower()
    total = 0
    for r in rows:
        pcid = r.get("parent_conversation_id")
        if not isinstance(pcid, str) or pcid.lower() != sid_low:
            continue
        tool = r.get("tool")
        if tool == "swarm":
            if r.get("action") == "add":
                total += max(1, len(r.get("worker_names") or []))
        elif tool == "invoke_subagent":
            total += 1
        elif tool == "run_workflow":
            total += max(1, len(r.get("child_conversation_ids") or []))
    return total


def check_spawn_envelope(
    tool_name,
    args,
    gate_root,
    session_id,
    routed_model=None,
    workflow_agents=None,
    call_id=None,
    workflow_scan_error=None,
):
    """Evaluate Mindful subagent flight envelope. Returns (decision_dict_or_none, overwrite_dict, shadow_notes)."""
    if not gate_root or tool_name not in ("swarm", "invoke_subagent", "run_workflow"):
        return None, {}, []
    args = args if isinstance(args, dict) else {}

    doc, _err = load_harness(gate_root)
    sp = doc["spawns"]

    # Handle `swarm(action="model")` cross-vendor judge check separately (no new workers spawned).
    if tool_name == "swarm":
        action = args.get("action")
        if action == "model":
            violations = []
            if sp["require_cross_vendor_judge"]:
                parent_model, _src = resolve_parent_model(gate_root, doc)
                target = args.get("name")
                new_model = routed_model or args.get("model") or args.get("Model")
                if target == "all":
                    rows = _spawns_rows(gate_root)
                    for judge_name in _active_judge_workers(rows, session_id):
                        v = _check_cross_vendor_model(judge_name, new_model, parent_model)
                        if v and v not in violations:
                            violations.append(v)
                elif isinstance(target, str) and target and JUDGE_ROLE_RE.search(target):
                    v = _check_cross_vendor_model(target, new_model, parent_model)
                    if v:
                        violations.append(v)
            if violations:
                reason = "lucid-lab harness (autonomy={}): {}.".format(doc["autonomy"], "; ".join(violations))
                if doc["enforcement"] == "shadow":
                    return None, {}, ["[lucid-lab harness shadow] would deny: " + reason]
                return {"decision": "deny", "reason": reason}, {}, []
            return None, {}, []
        if action != "add":
            return None, {}, []

    # Lazily scan workflow agents if caller passed tool_name="run_workflow" directly without pre-scanning.
    if tool_name == "run_workflow" and workflow_agents is None and workflow_scan_error is None:
        try:
            import guardrails as gr
            workflow_agents, _editing, _unresolved, workflow_scan_error = gr.scan_workflow_agents(args, gate_root)
        except Exception:
            workflow_agents = []

    requested = _worker_count_requested(tool_name, args, workflow_agents=workflow_agents)
    violations = []

    if tool_name == "run_workflow" and workflow_scan_error:
        has_envelope = any(
            (
                sp["max_workers_per_turn"] is not None,
                sp["max_total_spawns"] is not None,
                sp["max_depth"] is not None,
                sp["require_cross_vendor_judge"],
            )
        )
        if has_envelope:
            violations.append(workflow_scan_error)

    if sp["max_workers_per_turn"] is not None and requested > sp["max_workers_per_turn"]:
        violations.append("requested {} worker(s) exceeds max_workers_per_turn ({})".format(
            requested, sp["max_workers_per_turn"]))

    if sp["require_cross_vendor_judge"]:
        parent_model, _src = resolve_parent_model(gate_root, doc)
        if tool_name in ("swarm", "invoke_subagent"):
            role_text = str(args.get("name") or args.get("Role") or "")
            if JUDGE_ROLE_RE.search(role_text):
                child_model = routed_model or args.get("model") or args.get("Model")
                v = _check_cross_vendor_model(role_text, child_model, parent_model)
                if v:
                    violations.append(v)
        elif tool_name == "run_workflow" and isinstance(workflow_agents, list):
            for ag in workflow_agents:
                if not isinstance(ag, dict):
                    continue
                role_text = ag.get("role") or ""
                if not role_text and isinstance(ag.get("prompt"), str) and ag["prompt"].strip():
                    role_text = ag["prompt"].strip().splitlines()[0]
                if role_text and JUDGE_ROLE_RE.search(role_text):
                    v = _check_cross_vendor_model(
                        role_text,
                        ag.get("model"),
                        parent_model,
                        child_model_resolved=bool(ag.get("model_resolved", True)),
                    )
                    if v and v not in violations:
                        violations.append(v)
                elif ag.get("has_kwargs"):
                    v = "run_workflow agent() uses **kwargs; cannot verify cross-vendor judge policy statically"
                    if v not in violations:
                        violations.append(v)

    # Check depth and total spawns (with lock-protected reservation for parallel PreToolUse calls).
    need_rows = (sp["max_depth"] is not None and requested > 0) or (
        sp["max_total_spawns"] is not None and bool(session_id) and requested > 0
    )
    need_reservation = sp["max_total_spawns"] is not None and bool(session_id) and requested > 0

    if need_reservation:
        import gate
        res_root = _reservation_root(gate_root)
        res_path = os.path.join(res_root, STATE_DIR, RESERVATIONS_FILENAME)
        with gate.state_lock(res_root, "spawns"):
            rows = _spawns_rows(gate_root)
            if sp["max_depth"] is not None:
                depth = _session_spawn_depth(rows, session_id)
                if depth >= sp["max_depth"]:
                    violations.append("delegation depth {} reaches harness max_depth ({})".format(
                        depth, sp["max_depth"]))
            now = time.time()
            active_res = _read_active_reservations(res_path, rows, now)
            sid_low = str(session_id).lower()
            prior_committed = _committed_spawn_total(rows, session_id)
            prior_reserved = sum(
                int(r.get("count", 1))
                for r in active_res
                if str(r.get("parent_conversation_id") or "").lower() == sid_low
                and not (call_id and r.get("call_id") == call_id)
            )
            prior = prior_committed + prior_reserved
            if prior + requested > sp["max_total_spawns"]:
                violations.append("session spawn total {} + {} exceeds max_total_spawns ({})".format(
                    prior, requested, sp["max_total_spawns"]))
            # Record reservation only when this call will be allowed to proceed.
            if not violations or doc["enforcement"] == "shadow":
                filtered = [
                    r for r in active_res
                    if not (
                        call_id
                        and r.get("call_id") == call_id
                        and str(r.get("parent_conversation_id") or "").lower() == sid_low
                    )
                ]
                filtered.append({
                    "ts": now,
                    "parent_conversation_id": session_id,
                    "call_id": call_id,
                    "count": requested,
                    "tool": tool_name,
                })
                _write_reservations(res_path, filtered)
    elif need_rows:
        rows = _spawns_rows(gate_root)
        if sp["max_depth"] is not None:
            depth = _session_spawn_depth(rows, session_id)
            if depth >= sp["max_depth"]:
                violations.append("delegation depth {} reaches harness max_depth ({})".format(
                    depth, sp["max_depth"]))

    shadow_notes = []
    if violations:
        reason = "lucid-lab harness (autonomy={}): {}.".format(doc["autonomy"], "; ".join(violations))
        if doc["enforcement"] == "shadow":
            shadow_notes.append("[lucid-lab harness shadow] would deny: " + reason)
        else:
            return {"decision": "deny", "reason": reason}, {}, []

    overwrite = {}
    if sp["inject_preamble"]:
        preamble = build_worker_preamble(gate_root, doc, session_id)
        if tool_name == "swarm":
            brief = args.get("brief")
            if isinstance(brief, str) and PREAMBLE_MARKER not in brief:
                overwrite["brief"] = preamble + brief
        elif tool_name == "invoke_subagent":
            prompt = args.get("Prompt")
            if isinstance(prompt, str) and PREAMBLE_MARKER not in prompt:
                overwrite["Prompt"] = preamble + prompt

    return None, overwrite, shadow_notes


def matching_breakpoint(root, command):
    """Return the first configured `between_steps` breakpoint matched by `command`, or None."""
    if not root or not isinstance(command, str) or not command.strip():
        return None
    doc, _err = load_harness(root)
    steps = doc["breakpoints"].get("between_steps") or []
    if not steps:
        return None
    for step in steps:
        if re.search(r"(?:^|[/\s'\"])" + re.escape(step) + r"(?:[._/]|$|\s|'|\")", command):
            return step
    return None


def format_preview(root, session_id=None, config=None, host=None):
    """Deterministic preflight preview (`mode preview` / `ll mode preview`), safe pre-`init` (zero disk writes)."""
    import mode as mode_mod
    import model_tier
    gate_initialized = bool(root and mode_mod._is_initialized(root))
    st = mode_mod.resolve(root, session_id) if root else mode_mod.default_state(session_id)
    doc, h_err = load_harness(root) if root else (default_harness_doc(), None)
    models_doc, _m_err = model_tier.load_models_doc(root) if root else (model_tier.default_models_doc(), None)
    host_name, caps = mode_mod.host_capabilities(host)
    plan_hash = (_active_plan_hash(root, session_id) or "none") if gate_initialized else "none"
    sp = doc["spawns"]
    ws = doc["write_scope"]
    bps = doc["breakpoints"].get("between_steps") or []
    parent_model, parent_src = resolve_parent_model(root, doc)
    ag_only = "" if host_name == "antigravity" else " (Antigravity-only — prompt-only on {})".format(host_name)

    lines = [
        "lucid-lab flight preview: {}".format(mode_mod.badge(st, config)),
    ]
    if not gate_initialized:
        lines.append("  gate:           not initialized (run /lucid-lab:init)")
    lines.extend([
        "  active plan:    {}".format(plan_hash),
        "  harness:        autonomy={} · enforcement={}{}".format(
            doc["autonomy"], doc["enforcement"], " (warning: {})".format(h_err) if h_err else ""),
        "  write scope:    mode={}{}".format(
            ws["mode"],
            " · allow={} · deny={}".format(len(ws["allow_globs"]), len(ws["deny_globs"]))
            if (ws["allow_globs"] or ws["deny_globs"]) else "",
        ),
        "  spawn envelope: max_per_turn={} · max_total={} · max_depth={} · inject_preamble={} · cross_vendor_judge={}{}".format(
            sp["max_workers_per_turn"] if sp["max_workers_per_turn"] is not None else "unlimited",
            sp["max_total_spawns"] if sp["max_total_spawns"] is not None else "unlimited",
            sp["max_depth"] if sp["max_depth"] is not None else "unlimited",
            "on" if sp["inject_preamble"] else "off",
            "on" if sp["require_cross_vendor_judge"] else "off",
            ag_only,
        ),
        "  breakpoints:    {}".format(", ".join(bps) if bps else "none (Plan status / Human gate only)"),
        "  model routing:  default_tier={} · auto_route_swarm={}{}".format(
            models_doc.get("default_tier", "inherit"),
            "on" if models_doc.get("auto_route_swarm") else "off",
            ag_only,
        ),
        "  host ({}): enforced [{}]{}".format(
            host_name,
            ", ".join(caps["enforced"]),
            "; prompt-only [{}]".format(", ".join(caps["prompt_only"])) if caps["prompt_only"] else "",
        ),
    ])
    if sp["require_cross_vendor_judge"] and not vendor_family(parent_model):
        extra = " (unrecognized: {}; set parent_model in .lucid-lab/harness.json or LL_PARENT_MODEL)".format(
            parent_model
        ) if parent_model else " (set parent_model in .lucid-lab/harness.json or LL_PARENT_MODEL)"
        lines.append(
            "  WARNING: parent_model unset — judge spawns require explicit cross-vendor model{}.".format(extra)
        )
    elif parent_model and parent_src:
        lines.append("  parent model:   {} ({})".format(parent_model, parent_src))
    lines.append("  switch: type `mode harness <default|supervised|airlock|enforce|shadow>`")
    return "\n".join(lines)
