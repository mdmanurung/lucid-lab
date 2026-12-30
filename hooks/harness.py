#!/usr/bin/env python3
"""Mindful Harness Flight Controller (`.lucid-lab/harness.json`, `lucid-lab.harness.v1`).

Provides 3 named Mindful profiles (`standard`, `supervised`, `airlock`) plus
`enforcement: "shadow" | "enforce"` calibration mode without adding keys to the
frozen 25-key `.lucid-lab/gate.json`:
  - All-4-host `write_scope` allowlist (`off` | `analysis` | `plan` | `custom`)
  - Subagent flight envelope (`max_workers_per_turn`, `max_total_spawns`, `max_depth`,
    hook-enforced worker contract preamble injection via `overwrite`, cross-vendor judge lock)
  - Plan-declared step breakpoints (`breakpoints.between_steps`)
  - Deterministic preflight preview (`mode preview` / `ll mode preview`)

Stdlib only; Python 3.12+. Fails open cleanly when `.lucid-lab/harness.json` is absent.
"""

import copy
import fnmatch
import json
import os
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SCHEMA = "lucid-lab.harness.v1"
SCHEMA_VERSION = 1
STATE_DIR = ".lucid-lab"
FILENAME = "harness.json"
VALID_PROFILES = ("standard", "supervised", "airlock")
VALID_ENFORCEMENTS = ("enforce", "shadow")
VALID_WRITE_MODES = ("off", "analysis", "plan", "custom")
JUDGE_ROLE_RE = re.compile(r"(?:^|[-_])(judge|reviewer|interrogat\w*|auditor|adversar\w*)(?:$|[-_])", re.I)
PATCH_TARGET_RE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+?)\s*$", re.M)
PREAMBLE_MARKER = "[MINDFUL HARNESS"
ALWAYS_EXEMPT_GLOBS = (
    "HANDOFF.md",
    "logs/decisions.tsv",
    "*/logs/decisions.tsv",
    "*/*/logs/decisions.tsv",
    ".lucid-lab-artifacts/**",
    ".lucid-lab-artifacts/*",
    "todo/**",
    "todo/*",
    "labbook/**",
    "labbook/*",
)

PROFILES = {
    "standard": {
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


def harness_path(root):
    return os.path.join(root, STATE_DIR, FILENAME)


def default_harness_doc(profile="standard"):
    prof = profile if profile in VALID_PROFILES else "standard"
    base = copy.deepcopy(PROFILES[prof])
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "profile": prof,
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
    raw_prof = raw.get("profile", "standard")
    if raw_prof not in VALID_PROFILES:
        errors.append("invalid profile {!r}".format(raw_prof))
        raw_prof = "standard"
    doc = default_harness_doc(raw_prof)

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

    bp = raw.get("breakpoints")
    if isinstance(bp, dict) and isinstance(bp.get("between_steps"), list):
        doc["breakpoints"]["between_steps"] = [str(x).strip() for x in bp["between_steps"] if isinstance(x, str) and x.strip()]

    return doc, "; ".join(errors) if errors else None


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


def _glob_match(rel_path, pattern):
    rel = rel_path.replace(os.sep, "/").lstrip("./")
    pat = pattern.replace(os.sep, "/").lstrip("./")
    if pat.endswith("/**"):
        prefix = pat[:-3].rstrip("/")
        return rel == prefix or rel.startswith(prefix + "/")
    if pat.endswith("/"):
        prefix = pat.rstrip("/")
        return rel == prefix or rel.startswith(prefix + "/")
    return fnmatch.fnmatch(rel, pat)


def _is_exempt(rel_path):
    return any(_glob_match(rel_path, pat) for pat in ALWAYS_EXEMPT_GLOBS)


def _edit_targets_from_event(event):
    tool = event.get("tool_name") or ""
    ti = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        target = ti.get("file_path") or ti.get("notebook_path") or ""
        return [target] if isinstance(target, str) and target.strip() else []
    if tool == "apply_patch":
        cmd = ti.get("command") or ti.get("patchText") or ti.get("patch") or ""
        return PATCH_TARGET_RE.findall(cmd) if isinstance(cmd, str) else []
    return []


def _plan_and_focus_globs(root, session_id, ws_mode):
    import gate
    globs = []
    try:
        cfg = gate.load_config(root)
        approvals = gate.active_approvals(root, cfg, session_id=session_id or "") or []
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

    violations = []
    for raw in targets:
        full = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
        if not (full == real_root or full.startswith(real_root + os.sep)):
            continue
        rel = os.path.relpath(full, real_root).replace(os.sep, "/")
        if rel.startswith(".lucid-lab/") or rel == ".lucid-lab" or _is_exempt(rel):
            continue
        if any(_glob_match(rel, pat) for pat in ws["deny_globs"]):
            violations.append("{} matches harness deny_globs".format(rel))
            continue
        if ws["mode"] != "off":
            if not allow_globs or not any(_glob_match(rel, pat) for pat in allow_globs):
                violations.append("{} is outside Mindful write_scope (mode={})".format(rel, ws["mode"]))

    if not violations:
        return None
    reason = (
        "lucid-lab harness (profile={}): {}; adjust `.lucid-lab/harness.json` or approve a plan covering this path."
    ).format(doc["profile"], "; ".join(violations))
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


def _spawns_rows(root):
    path = os.path.join(root, STATE_DIR, "spawns.jsonl")
    if not os.path.isfile(path) or os.path.islink(path):
        return []
    rows = []
    try:
        with open(path, "rb") as handle:
            length = handle.seek(0, 2)
            offset = max(0, length - 512 * 1024)
            handle.seek(offset)
            if offset:
                handle.readline()
            raw = handle.read(512 * 1024)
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


def _worker_count_requested(tool_name, args):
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
    return 0


def _active_plan_hash(root, session_id):
    try:
        import gate
        cfg = gate.load_config(root)
        active = gate.active_approvals(root, cfg, session_id=session_id or "") or []
        if active and isinstance(active[-1], dict):
            return active[-1].get("hash")
    except Exception:
        pass
    return None


def build_worker_preamble(root, doc, session_id=None):
    plan_hash = _active_plan_hash(root, session_id) or "none"
    parts = [
        "[MINDFUL HARNESS · profile={} · plan={} · write_scope={}]".format(
            doc["profile"], plan_hash, doc["write_scope"]["mode"]
        ),
        "Record impactful decisions, improvisations, or departures from prior agreements via `hooks/ll decide` "
        "(never drift silently); finish cleanly and surface every decision for feedback at the end.",
    ]
    rules_file = doc["spawns"].get("worker_rules_file")
    if rules_file:
        parts.append("Read `{}` before anything else.".format(rules_file))
    return " ".join(parts) + "\n\n"


def check_spawn_envelope(tool_name, args, gate_root, session_id, routed_model=None):
    """Evaluate Mindful subagent flight envelope. Returns (decision_dict_or_none, overwrite_dict, shadow_notes)."""
    if not gate_root or tool_name not in ("swarm", "invoke_subagent"):
        return None, {}, []
    if tool_name == "swarm" and args.get("action") != "add":
        return None, {}, []

    doc, _err = load_harness(gate_root)
    sp = doc["spawns"]
    requested = _worker_count_requested(tool_name, args)
    violations = []

    if sp["max_workers_per_turn"] is not None and requested > sp["max_workers_per_turn"]:
        violations.append("requested {} worker(s) exceeds max_workers_per_turn ({})".format(
            requested, sp["max_workers_per_turn"]))

    rows = None
    if sp["max_total_spawns"] is not None or sp["max_depth"] is not None:
        rows = _spawns_rows(gate_root)
    if sp["max_depth"] is not None and rows is not None:
        depth = _session_spawn_depth(rows, session_id)
        if depth >= sp["max_depth"]:
            violations.append("delegation depth {} reaches harness max_depth ({})".format(depth, sp["max_depth"]))
    if sp["max_total_spawns"] is not None and rows is not None and session_id:
        prior = sum(
            max(1, len(r.get("worker_names") or []))
            for r in rows
            if r.get("parent_conversation_id") == session_id
            and r.get("tool") in ("swarm", "invoke_subagent")
            and (r.get("tool") != "swarm" or r.get("action") == "add")
        )
        if prior + requested > sp["max_total_spawns"]:
            violations.append("session spawn total {} + {} exceeds max_total_spawns ({})".format(
                prior, requested, sp["max_total_spawns"]))

    if sp["require_cross_vendor_judge"]:
        role_text = str(args.get("name") or args.get("Role") or "")
        if JUDGE_ROLE_RE.search(role_text):
            parent_v = vendor_family(doc.get("parent_model"))
            child_model = routed_model or args.get("model") or args.get("Model")
            child_v = vendor_family(child_model)
            if parent_v and child_v and parent_v == child_v:
                violations.append(
                    "judge/reviewer role {!r} model {!r} ({}) matches parent vendor ({}); pick a cross-vendor model".format(
                        role_text, child_model, child_v, parent_v
                    )
                )

    shadow_notes = []
    if violations:
        reason = "lucid-lab harness (profile={}): {}.".format(doc["profile"], "; ".join(violations))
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
    """Deterministic preflight preview (`mode preview` / `ll mode preview`) before launching work."""
    import mode as mode_mod
    import model_tier
    st = mode_mod.resolve(root, session_id)
    doc, h_err = load_harness(root)
    models_doc, _m_err = model_tier.load_models_doc(root)
    host_name, caps = mode_mod.host_capabilities(host)
    plan_hash = _active_plan_hash(root, session_id) or "none"
    sp = doc["spawns"]
    ws = doc["write_scope"]
    bps = doc["breakpoints"].get("between_steps") or []

    lines = [
        "lucid-lab flight preview: {}".format(mode_mod.badge(st, config)),
        "  active plan:    {}".format(plan_hash),
        "  harness:        profile={} · enforcement={}{}".format(
            doc["profile"], doc["enforcement"], " (warning: {})".format(h_err) if h_err else ""),
        "  write scope:    mode={}{}".format(
            ws["mode"],
            " · allow={} · deny={}".format(len(ws["allow_globs"]), len(ws["deny_globs"]))
            if (ws["allow_globs"] or ws["deny_globs"]) else "",
        ),
        "  spawn envelope: max_per_turn={} · max_total={} · max_depth={} · inject_preamble={} · cross_vendor_judge={}".format(
            sp["max_workers_per_turn"] if sp["max_workers_per_turn"] is not None else "unlimited",
            sp["max_total_spawns"] if sp["max_total_spawns"] is not None else "unlimited",
            sp["max_depth"] if sp["max_depth"] is not None else "unlimited",
            "on" if sp["inject_preamble"] else "off",
            "on" if sp["require_cross_vendor_judge"] else "off",
        ),
        "  breakpoints:    {}".format(", ".join(bps) if bps else "none (Plan status / Human gate only)"),
        "  model routing:  default_tier={} · auto_route_swarm={}".format(
            models_doc.get("default_tier", "inherit"),
            "on" if models_doc.get("auto_route_swarm") else "off",
        ),
        "  host ({}): enforced [{}]{}".format(
            host_name,
            ", ".join(caps["enforced"]),
            "; prompt-only [{}]".format(", ".join(caps["prompt_only"])) if caps["prompt_only"] else "",
        ),
    ]
    return "\n".join(lines)
