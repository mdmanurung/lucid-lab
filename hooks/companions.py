"""Companion plugin integration hooks for lucid-coder and lucid-writer.

Reads "companions" from .lucid-lab/gate.json: "warn" (default; "off" under
"minimal", "block" under "strict"). Fails open if lucid-coder, lucid-writer,
or node is absent, or if a subprocess times out.

  SessionStart      compact summary of lucid-coder.yaml, contracts/*.yaml, and .lucid-writer/
  UserPromptSubmit  advisory focus bridge when focus switches to an analysis
  PreToolUse        contract approval guard (Bash) & claims.csv schema guard (Write/Bash)
  PostToolUse       debounced skill routing + lint.py / rules.js / contract.js feedback
  Stop              plan-card contract status + prose/ledger/code quality gate

Usage: companions.py [--host codex|opencode|antigravity] start|prompt|tool|post|stop
"""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
REPORT_SCRIPTS = os.path.join(REPO, "skills", "report", "scripts")
STATE_DIR = ".lucid-lab"
SEEN_FILE = "companions_seen.json"
MAX_SESSIONS = 40
CLI_TIMEOUT = 1.5
LINT_TIMEOUT = 2.0

for _p in (HERE, REPORT_SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import stateio  # noqa: E402
import watchdog  # noqa: E402

SKIP_DIRS = {
    ".lucid-lab", ".mycelium-extra", ".git", "node_modules",
    "renv", ".pixi", "venv", ".venv", "__pycache__",
}

CODE_EXT_LANG = {
    ".r": "r",
    ".py": "python",
    ".ipynb": "python",
}
PLOT_NAME = re.compile(r"^(?:plot|fig|theme\.|.*viz)", re.IGNORECASE)
PLOT_IMPORT = re.compile(
    r"\b(?:ggplot|geom_\w+|ComplexHeatmap|Heatmap\(|plotnine|matplotlib|plt\.|seaborn|sns\.|pacmap|save_panel)\b"
)

PROSE_EXCLUDE_FILES = {
    "plan.md", "tracker.md", "data_manifest.md", "provenance.md",
    "todo_registry.md", "handoff.md", "glossary.md", "glossary-map.md",
}
PROSE_EXCLUDE_DIRS = {"todo", "plans", "provenance", "journal", ".lucid-lab"}

RUNNERS = re.compile(
    r"^(?:Rscript|python[\d.]*|bash|sh|zsh|snakemake|sbatch|nextflow|quarto|marimo|jupyter)$"
)
RENDER_CMD = re.compile(r"\b(?:quarto\s+render|rmarkdown::render)\b")
READ_ONLY_CMDS = {"cat", "head", "tail", "less", "more", "ls", "rg", "grep", "git", "ll", "verify"}

env_budget = os.environ.get("LUCID_LAB_COMPANION_STOP_BUDGET")
try:
    STOP_BUDGET = float(env_budget) if env_budget else 6.0
except ValueError:
    STOP_BUDGET = 6.0


def companions_mode(root):
    """'off', 'warn', or 'block'. Default is 'warn' ('block' under strict, 'off' under minimal)."""
    if not root:
        return "off"
    try:
        with open(os.path.join(root, STATE_DIR, "gate.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            return "off"
        preset = data.get("preset", "standard")
        default = "block" if preset == "strict" else ("off" if preset == "minimal" else "warn")
        val = data.get("companions", default)
        return val if val in ("off", "warn", "block") else "warn"
    except (OSError, ValueError):
        return "off"


def _load_seen(root):
    path = os.path.join(root, STATE_DIR, SEEN_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"sessions": {}}


def _trim_seen(data):
    sessions = data.get("sessions", {})
    if len(sessions) > MAX_SESSIONS:
        ordered = sorted(
            sessions.items(),
            key=lambda kv: kv[1].get("updated_at", 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        data["sessions"] = dict(ordered[:MAX_SESSIONS])
    return data


def _save_seen(root, data):
    folder = os.path.join(root, STATE_DIR)
    if not os.path.isdir(folder):
        return
    _trim_seen(data)
    path = os.path.join(folder, SEEN_FILE)
    try:
        with stateio.locked(path + ".lock"):
            stateio.write(path, data)
    except (OSError, ValueError):
        pass


def _update_seen(root, updater):
    """Locked read-modify-write of companions_seen.json so concurrent hooks never clobber updates."""
    folder = os.path.join(root, STATE_DIR)
    if not os.path.isdir(folder):
        return
    path = os.path.join(folder, SEEN_FILE)
    try:
        with stateio.locked(path + ".lock"):
            cur = _load_seen(root)
            updater(cur)
            _trim_seen(cur)
            stateio.write(path, cur)
    except (OSError, ValueError):
        pass


def _session_bucket(data, sid):
    key = sid or "default"
    bucket = data["sessions"].setdefault(key, {})
    if not isinstance(bucket, dict):
        bucket = {}
        data["sessions"][key] = bucket
    bucket["updated_at"] = time.time()
    return bucket


def _rel_in_root(root, abs_path):
    try:
        real_root = os.path.realpath(root)
        real_path = os.path.realpath(abs_path)
        rel = os.path.relpath(real_path, real_root)
    except (OSError, ValueError):
        return None
    if rel == "." or rel.startswith(".." + os.sep) or rel == "..":
        return None
    parts = rel.replace("\\", "/").split("/")
    if any(p in SKIP_DIRS for p in parts):
        return None
    return rel.replace("\\", "/")


def _find_contract(root, rel_path):
    """Locate contracts/<analysis>.yaml for a path inside an analysis folder, if one exists."""
    parts = rel_path.split("/")
    candidates = []
    if len(parts) >= 2:
        slug = parts[1] if parts[0] in ("analysis", "nbs", "analyses") else parts[0]
        candidates.append(os.path.join(root, "contracts", slug + ".yaml"))
        candidates.append(os.path.join(root, parts[0], parts[1], "contracts", slug + ".yaml"))
        if parts[0] not in ("analysis", "nbs", "analyses"):
            candidates.append(os.path.join(root, parts[0], "contracts", parts[0] + ".yaml"))
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def _has_plot_markers(abs_path, name):
    if PLOT_NAME.match(name):
        return True
    try:
        with open(abs_path, encoding="utf-8", errors="replace") as handle:
            head = handle.read(65536)
        return bool(PLOT_IMPORT.search(head))
    except OSError:
        return False


def classify_code(root, abs_path):
    """Return (lang, is_plot, contract_path) or None if not scientific code."""
    rel = _rel_in_root(root, abs_path)
    if not rel:
        return None
    name = os.path.basename(rel)
    low = name.lower()
    ext = os.path.splitext(low)[1]
    lang = None
    if low in ("snakefile",) or ext == ".smk" or low.endswith(".marimo.py"):
        lang = "python"
    elif low == "_targets.r":
        lang = "r"
    elif ext in CODE_EXT_LANG:
        lang = CODE_EXT_LANG[ext]
    elif ext == ".nf":
        lang = "nextflow"
    if not lang:
        return None
    is_plot = _has_plot_markers(abs_path, name)
    contract = _find_contract(root, rel)
    return lang, is_plot, contract


def classify_prose(root, abs_path):
    """Return (is_prose, has_plots) for deliverable prose files, excluding operational state docs."""
    rel = _rel_in_root(root, abs_path)
    if not rel:
        return False, False
    parts = rel.lower().split("/")
    name = parts[-1]
    if name in PROSE_EXCLUDE_FILES or name.startswith("verify-"):
        return False, False
    if any(d in PROSE_EXCLUDE_DIRS for d in parts[:-1]):
        return False, False
    ext = os.path.splitext(name)[1]
    if ext in (".qmd", ".rmd", ".tex"):
        return True, _has_plot_markers(abs_path, name)
    if ext in (".md", ".txt"):
        in_deliverable_dir = (
            parts[0] in ("reports", "manuscript", "paper")
            or "/".join(parts[:2]) == ".living/findings"
        )
        if in_deliverable_dir or name.startswith(("report.", "manuscript.")):
            if name == "readme.md" and parts[0] not in ("reports", "manuscript", "paper"):
                return False, False
            return True, False
    return False, False


def is_claim_ledger(root, abs_path):
    rel = _rel_in_root(root, abs_path)
    return rel in (".lucid-writer/claims.csv", ".lucid-writer/evidence.csv")


def _run(cmd, cwd=None, env=None, timeout=CLI_TIMEOUT, deadline=None):
    try:
        return subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            timeout=watchdog.remaining(deadline, timeout),
        )
    except (OSError, subprocess.SubprocessError):
        return None


def coder_active_rules(coder_root, lang=None, rel_path=None, deadline=None):
    """Query lucid-coder's rules.js for active rules matching lang/rel_path."""
    node = shutil.which("node")
    if not coder_root or not node:
        return []
    rules_js = os.path.join(coder_root, "scripts", "rules.js")
    if not os.path.isfile(rules_js):
        return []
    import lucid_coder
    proc = _run([node, rules_js, "list", "--status", "active", "--json"], env=lucid_coder.rules_env(), deadline=deadline)
    if not proc or proc.returncode != 0:
        return []
    try:
        rules = json.loads(proc.stdout)
    except ValueError:
        return []
    if not isinstance(rules, list):
        return []
    matched = []
    for r in rules:
        if not isinstance(r, dict):
            continue
        rid = r.get("id") or ""
        topic = r.get("topic") or r.get("title") or ""
        rlang = (r.get("lang") or r.get("language") or "").lower()
        globs = r.get("globs") or r.get("paths") or []
        if rlang and lang and rlang not in ("all", "both", lang):
            continue
        if isinstance(globs, list) and globs and rel_path:
            if not any(fnmatch.fnmatch(rel_path, str(g)) for g in globs):
                continue
        label = "{} ({})".format(rid, topic) if topic else rid
        if label:
            matched.append(label)
    return matched


def coder_contract_status(coder_root, contract_path, deadline=None):
    """Run contract.js status (+ asks if not approved). Returns dict or None."""
    node = shutil.which("node")
    if not coder_root or not node or not contract_path or not os.path.isfile(contract_path):
        return None
    script = os.path.join(coder_root, "scripts", "contract.js")
    if not os.path.isfile(script):
        return None
    proc = _run([node, script, "status", contract_path], deadline=deadline)
    if not proc:
        return None
    status_map = {0: "approved", 2: "not approved", 3: "approval stale", 1: "invalid"}
    status = status_map.get(proc.returncode, "unknown")
    summary = (proc.stdout or proc.stderr or "").strip().splitlines()
    asks = []
    if proc.returncode != 0:
        aproc = _run([node, script, "asks", contract_path], deadline=deadline)
        if aproc and aproc.stdout:
            asks = [line.strip() for line in aproc.stdout.splitlines() if line.strip()]
    return {
        "status": status,
        "code": proc.returncode,
        "asks": asks,
        "summary": summary[0] if summary else status,
    }


def writer_lint(writer_root, file_path, strict=False, deadline=None):
    if not writer_root or not os.path.isfile(file_path):
        return 0, []
    import lucid_writer
    script = lucid_writer.script_path("lint.py")
    if not script:
        cand = os.path.join(writer_root, "skills", "lucid-writer", "scripts", "lint.py")
        script = cand if os.path.isfile(cand) else None
    if not script:
        return 0, []
    cmd = [sys.executable, script, "--json"]
    if strict:
        cmd.append("--strict")
    cmd.append(file_path)
    proc = _run(cmd, timeout=LINT_TIMEOUT, deadline=deadline)
    if not proc:
        return 0, []
    try:
        issues = json.loads(proc.stdout)
        return proc.returncode, issues if isinstance(issues, list) else []
    except ValueError:
        return 0, []


def writer_qualifier_check(writer_root, root, rel_path, abs_path, ledger_path, deadline=None):
    if not writer_root or not os.path.isfile(abs_path):
        return 0, []
    script = os.path.join(writer_root, "skills", "lucid-writer", "scripts", "qualifier_check.py")
    if not os.path.isfile(script):
        return 0, []
    has_ledger = bool(ledger_path and os.path.isfile(ledger_path))
    head_proc = _run(["git", "-C", root, "show", "HEAD:" + rel_path], deadline=deadline)
    tmp_src = None
    try:
        if head_proc and head_proc.returncode == 0:
            fd, tmp_src = tempfile.mkstemp(prefix="ll_qual_src_", suffix=os.path.splitext(rel_path)[1])
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(head_proc.stdout)
            src_path = tmp_src
        elif has_ledger:
            src_path = abs_path
        else:
            return 0, []
        cmd = [sys.executable, script, "--json"]
        if has_ledger:
            cmd.extend(["--ledger", ledger_path])
        cmd.extend([src_path, abs_path])
        proc = _run(cmd, timeout=LINT_TIMEOUT, deadline=deadline)
        if not proc:
            return 0, []
        try:
            issues = json.loads(proc.stdout)
            return proc.returncode, issues if isinstance(issues, list) else []
        except ValueError:
            return 0, []
    finally:
        if tmp_src:
            try:
                os.remove(tmp_src)
            except OSError:
                pass


def writer_validate_ledger(writer_root, ledger_path, strict=False, deadline=None):
    if not writer_root or not os.path.isfile(ledger_path):
        return 0, ""
    script = os.path.join(writer_root, "skills", "lucid-writer", "scripts", "validate_ledger.py")
    if not os.path.isfile(script):
        return 0, ""
    cmd = [sys.executable, script]
    if strict:
        cmd.append("--strict")
    cmd.append(ledger_path)
    proc = _run(cmd, timeout=LINT_TIMEOUT, deadline=deadline)
    if not proc:
        return 0, ""
    out = (proc.stdout or proc.stderr or "").strip()
    return proc.returncode, out


def writer_active_rules(writer_root, root, deadline=None):
    if not writer_root:
        return []
    script = os.path.join(writer_root, "skills", "lucid-writer", "scripts", "rules.py")
    if not os.path.isfile(script):
        return []
    proc = _run([sys.executable, script, "list", "--status", "active", "--json"], cwd=root, deadline=deadline)
    if not proc or proc.returncode != 0:
        return []
    try:
        rules = json.loads(proc.stdout)
    except ValueError:
        return []
    if not isinstance(rules, list):
        return []
    out = []
    for r in rules:
        if isinstance(r, dict):
            rid = r.get("id") or ""
            text = r.get("rule") or r.get("topic") or ""
            out.append("{} ({})".format(rid, text[:50]) if text else rid)
    return [x for x in out if x]


def _all_contracts(root):
    found = []
    cdir = os.path.join(root, "contracts")
    if os.path.isdir(cdir):
        for name in sorted(os.listdir(cdir)):
            if name.endswith(".yaml") and os.path.isfile(os.path.join(cdir, name)):
                found.append(os.path.join(cdir, name))
    return found


def _on_start(root, event, coder_root, writer_root, deadline=None):
    has_coder_yaml = os.path.isfile(os.path.join(root, "lucid-coder.yaml"))
    contracts = _all_contracts(root)
    writer_dir = os.path.join(root, ".lucid-writer")
    has_writer_dir = os.path.isdir(writer_dir)
    if not (has_coder_yaml or contracts or has_writer_dir):
        return {}
    lines = ["lucid-lab companions:"]
    if has_coder_yaml or contracts:
        parts = []
        if has_coder_yaml:
            parts.append("lucid-coder.yaml present")
        if contracts:
            statuses = []
            for cp in contracts[:3]:
                rel = os.path.relpath(cp, root)
                st = coder_contract_status(coder_root, cp, deadline=deadline)
                statuses.append("{}: {}".format(rel, st["status"] if st else "present"))
            parts.append("contracts (" + ", ".join(statuses) + ")")
        if coder_root:
            n_rules = len(coder_active_rules(coder_root, deadline=deadline))
            if n_rules:
                parts.append("{} active lucid-coder rules".format(n_rules))
        lines.append("  coder: " + "; ".join(parts))
    if has_writer_dir:
        wparts = []
        if os.path.isfile(os.path.join(writer_dir, "voice.md")):
            wparts.append("voice.md")
        if os.path.isfile(os.path.join(writer_dir, "claims.csv")):
            wparts.append("claims.csv")
        if os.path.isfile(os.path.join(writer_dir, "rules.json")):
            wparts.append("rules.json")
        if writer_root:
            n_wrules = len(writer_active_rules(writer_root, root, deadline=deadline))
            if n_wrules:
                wparts.append("{} active writing rules".format(n_wrules))
        lines.append("  writer: " + (", ".join(wparts) or ".lucid-writer/ present"))
    text = "\n".join(lines)
    return {
        "systemMessage": text,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text},
    }


def _on_prompt(root, event, coder_root, writer_root, deadline=None):
    sid = event.get("session_id")
    if not sid:
        return {}
    import focus
    try:
        episode = focus.open_episode(focus.read(root, sid))
    except (focus.FocusError, OSError):
        return {}
    if not episode:
        return {}
    seen = _load_seen(root)
    bucket = _session_bucket(seen, sid)
    fid = episode.get("focus_id")
    if not fid or bucket.get("focus_reported") == fid:
        return {}
    rel_analysis = episode.get("analysis_path") or ""
    slug = os.path.basename(rel_analysis.rstrip("/"))
    contract = os.path.join(root, "contracts", slug + ".yaml")
    if not os.path.isfile(contract):
        contract = os.path.join(root, rel_analysis, "contracts", slug + ".yaml")
    has_contract = os.path.isfile(contract)
    has_coder_yaml = os.path.isfile(os.path.join(root, "lucid-coder.yaml"))
    has_writer = os.path.isdir(os.path.join(root, ".lucid-writer"))
    if not (coder_root or writer_root or has_contract or has_coder_yaml or has_writer):
        return {}
    notes = []
    if has_contract:
        st = coder_contract_status(coder_root, contract, deadline=deadline)
        notes.append("contract {}: {}".format(
            os.path.relpath(contract, root), st["status"] if st else "present"))
    if coder_root:
        rules = coder_active_rules(coder_root, deadline=deadline)
        if rules:
            notes.append("lucid-coder rules: " + ", ".join(rules[:5]))
    if has_writer:
        notes.append(".lucid-writer/ active")
    if not notes:
        return {}
    def _record_focus(cur):
        _session_bucket(cur, sid)["focus_reported"] = fid
    _update_seen(root, _record_focus)
    ctx = "lucid-lab companions (focus {}): {}.".format(rel_analysis, "; ".join(notes))
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ctx}}


def _command_script_targets(root, command):
    import shlex
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    if not words:
        return []
    head = os.path.basename(words[0])
    if head in READ_ONLY_CMDS:
        return []
    has_runner = bool(RUNNERS.match(head)) or any(RUNNERS.match(os.path.basename(w)) for w in words[:4])
    if not has_runner:
        return []
    targets = []
    for w in words[1:]:
        if w.startswith("-"):
            continue
        cand = os.path.abspath(os.path.join(root, w)) if not os.path.isabs(w) else w
        rel = _rel_in_root(root, cand)
        if rel and os.path.splitext(rel)[1].lower() in (".r", ".py", ".sh", ".smk", ".qmd", ".rmd", ".ipynb"):
            targets.append((rel, cand))
    return targets


def _on_tool(root, event, mode, coder_root, writer_root, deadline=None):
    import loop_guard
    problems = []
    edit_paths = loop_guard.edit_targets(event)
    if edit_paths and writer_root:
        for abs_path in edit_paths:
            if _rel_in_root(root, abs_path) == ".lucid-writer/claims.csv":
                _, data = loop_guard._tool_name_and_input(event)
                content = data.get("content") if isinstance(data.get("content"), str) else data.get("Content")
                if isinstance(content, str):
                    with tempfile.TemporaryDirectory() as tmp:
                        tmp_claims = os.path.join(tmp, "claims.csv")
                        with open(tmp_claims, "w", encoding="utf-8") as handle:
                            handle.write(content)
                        ev = os.path.join(root, ".lucid-writer", "evidence.csv")
                        if os.path.isfile(ev):
                            shutil.copy2(ev, os.path.join(tmp, "evidence.csv"))
                        rc, out = writer_validate_ledger(writer_root, tmp_claims, deadline=deadline)
                        if rc != 0:
                            problems.append("claims.csv failed validate_ledger: " + (out.splitlines()[0] if out else "invalid schema"))
    cmd = loop_guard.command_of(event)
    if cmd:
        cwd = event.get("cwd") or root
        if coder_root and shutil.which("node"):
            checked_contracts = set()
            for rel, _abs in _command_script_targets(cwd, cmd):
                repo_rel = _rel_in_root(root, os.path.join(cwd, rel) if not os.path.isabs(rel) else rel) or rel
                contract = _find_contract(root, repo_rel)
                if not contract or contract in checked_contracts:
                    continue
                checked_contracts.add(contract)
                st = coder_contract_status(coder_root, contract, deadline=deadline)
                if st and st["code"] != 0:
                    asks_note = " (open asks: {})".format(", ".join(st["asks"][:3])) if st["asks"] else ""
                    problems.append("contract `{}` is {}{}; settle asks and run `contract.js approve` before `{}`.".format(
                        os.path.relpath(contract, root), st["status"], asks_note, repo_rel))
        if writer_root and RENDER_CMD.search(cmd):
            ledger = os.path.join(root, ".lucid-writer", "claims.csv")
            if os.path.isfile(ledger):
                rc, out = writer_validate_ledger(writer_root, ledger, deadline=deadline)
                if rc != 0:
                    problems.append("`.lucid-writer/claims.csv` failed validate_ledger before render: " + (out.splitlines()[0] if out else "invalid"))
    if not problems:
        return {}
    text = "lucid-lab companions: " + " ".join(problems)
    if mode == "block":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": text + ' Set "companions": "warn" or "off" in .lucid-lab/gate.json to allow.',
            }
        }
    return {
        "systemMessage": text,
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text},
    }


def _on_post(root, event, coder_root, writer_root, deadline=None):
    if event.get("hook_event_name") == "PostToolUseFailure":
        return {}
    if isinstance(event.get("error"), str) and event["error"].strip():
        return {}
    import loop_guard
    targets = loop_guard.edit_targets(event)
    if not targets:
        return {}
    sid = event.get("session_id")
    seen = _load_seen(root)
    bucket = _session_bucket(seen, sid)
    post_seen = dict(bucket.get("post_seen") or {})

    directives = []
    user_alerts = []
    post_updates = {}
    turn_updates = {}

    for abs_path in targets:
        if not os.path.isfile(abs_path):
            continue
        rel = _rel_in_root(root, abs_path)
        if not rel:
            continue
        try:
            st = os.stat(abs_path)
            stamp = [st.st_size, st.st_mtime_ns]
        except OSError:
            continue

        if is_claim_ledger(root, abs_path):
            turn_updates[rel] = stamp
            if writer_root and rel.endswith("claims.csv"):
                rc, out = writer_validate_ledger(writer_root, abs_path, deadline=deadline)
                if rc != 0:
                    msg = "lucid-writer claims.csv validation failed: " + (out.splitlines()[0] if out else "invalid schema")
                    directives.append(msg)
                    user_alerts.append(msg)
            continue

        prose, prose_plots = classify_prose(root, abs_path)
        if prose:
            turn_updates[rel] = stamp
            has_writer_dir = os.path.isdir(os.path.join(root, ".lucid-writer"))
            if writer_root or has_writer_dir:
                rc, issues = writer_lint(writer_root, abs_path, strict=False, deadline=deadline)
                digest = hashlib.sha256(json.dumps(issues, sort_keys=True).encode("utf-8")).hexdigest()[:12]
                if post_seen.get("prose:" + rel) != digest:
                    post_seen["prose:" + rel] = digest
                    post_updates["prose:" + rel] = digest
                    parts = ["Load `lucid-writer` for `{}` (enforce evidence ceiling, plain prose".format(rel)]
                    if os.path.isfile(os.path.join(root, ".lucid-writer", "voice.md")):
                        parts[0] += ", `.lucid-writer/voice.md`"
                    parts[0] += ")."
                    if prose_plots:
                        parts.append("Also apply `figure-style` / `visualization-style.md` for embedded plots.")
                    if issues:
                        top = sorted(issues, key=lambda x: {"release": 0, "review": 1, "style": 2}.get(x.get("severity"), 3))[:5]
                        lines = ["L{}: [{}] {}".format(x.get("line") or "?", x.get("severity", "note"), x.get("message", "")) for x in top]
                        parts.append("lint.py ({} flag(s)): {}".format(len(issues), "; ".join(lines)))
                        if any(x.get("severity") == "release" for x in issues):
                            user_alerts.append("lucid-writer lint.py found release-tier flags in `{}`.".format(rel))
                    directives.append(" ".join(parts))
            continue

        code_info = classify_code(root, abs_path)
        if code_info:
            lang, is_plot, contract = code_info
            turn_updates[rel] = stamp
            if coder_root or contract:
                rules = coder_active_rules(coder_root, lang=lang, rel_path=rel, deadline=deadline) if coder_root else []
                cst = coder_contract_status(coder_root, contract, deadline=deadline) if contract else None
                key_state = json.dumps([is_plot, rules, cst["status"] if cst else None])
                if post_seen.get("code:" + rel) != key_state:
                    post_seen["code:" + rel] = key_state
                    post_updates["code:" + rel] = key_state
                    parts = ["Apply `lucid-coder` conventions to `{}`.".format(rel)]
                    if is_plot:
                        parts.append("Plotting detected: load `figure-style` and follow `skills/core/references/visualization-style.md`.")
                    if rules:
                        parts.append("Active rules: " + ", ".join(rules[:6]) + ".")
                    if cst and cst["code"] != 0:
                        msg = "Contract `{}` is {}.".format(os.path.relpath(contract, root), cst["status"])
                        parts.append(msg)
                        user_alerts.append("lucid-coder: " + msg)
                    directives.append(" ".join(parts))

    if turn_updates or post_updates:
        def _merge_post(cur):
            cb = _session_bucket(cur, sid)
            cb.setdefault("turn_edits", {}).update(turn_updates)
            cb.setdefault("post_seen", {}).update(post_updates)
        _update_seen(root, _merge_post)
    if not directives:
        return {}
    reply = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n\n".join(directives)}}
    if user_alerts:
        reply["systemMessage"] = " ".join(user_alerts)
    return reply


def plan_card_notice(text, root, host=None, deadline=None):
    """Contract status addendum for a plan card when PLAN_STATUS is present."""
    if not text or not root or companions_mode(root) == "off":
        return None
    import gate
    import lucid_coder
    if not gate.PLAN_STATUS.search(text):
        return None
    coder_root = lucid_coder.root(host)
    if not coder_root or not shutil.which("node"):
        return None
    paths = gate.plan_paths_in(root, gate.plan_table(text, every_cell=True))
    contracts = []
    for p in paths:
        c = _find_contract(root, p.replace("\\", "/"))
        if c and c not in contracts:
            contracts.append(c)
    if not contracts:
        return None
    items = []
    for cp in contracts[:3]:
        st = coder_contract_status(coder_root, cp, deadline=deadline)
        if st:
            items.append("{} ({})".format(os.path.relpath(cp, root), st["status"]))
    return "lucid-lab companions · contract: " + ", ".join(items) if items else None


def _configured_python_lint(root, abs_path, deadline=None):
    if not shutil.which("ruff"):
        return None
    has_cfg = any(os.path.isfile(os.path.join(root, f)) for f in ("ruff.toml", ".ruff.toml"))
    if not has_cfg:
        pyproj = os.path.join(root, "pyproject.toml")
        if os.path.isfile(pyproj):
            try:
                has_cfg = "[tool.ruff]" in open(pyproj, encoding="utf-8", errors="replace").read()
            except OSError:
                pass
    if not has_cfg:
        return None
    proc = _run([shutil.which("ruff"), "check", "--quiet", abs_path], deadline=deadline)
    if proc and proc.returncode != 0:
        first = (proc.stdout or proc.stderr or "").strip().splitlines()
        return "ruff check failed" + (": " + first[0] if first else "")
    return None


def _configured_r_lint(root, abs_path, deadline=None):
    if not shutil.which("air"):
        return None
    if not any(os.path.isfile(os.path.join(root, f)) for f in ("air.toml", ".air.toml")):
        return None
    proc = _run([shutil.which("air"), "format", "--check", abs_path], deadline=deadline)
    if proc and proc.returncode != 0:
        return "air format --check failed"
    return None


def _on_stop(root, event, mode, coder_root, writer_root, after=None, deadline=None):
    stop_active = bool(event.get("stop_hook_active") or event.get("continuationActive"))
    host = event.get("host")
    card_line = plan_card_notice(event.get("last_assistant_message") or "", root, host=host, deadline=deadline)

    sid = event.get("session_id")
    seen = _load_seen(root)
    bucket = _session_bucket(seen, sid)
    turn_edits = bucket.get("turn_edits") or {}
    stop_seen = bucket.setdefault("stop_seen", {})

    stop_deadline = time.monotonic() + STOP_BUDGET
    if deadline is not None:
        stop_deadline = min(stop_deadline, float(deadline) - 1.0)
    blocking = []
    advisory = []
    pending_updates = []
    inspected_edits = []
    ledger_path = os.path.join(root, ".lucid-writer", "claims.csv")
    if not os.path.isfile(ledger_path):
        ledger_path = None

    for rel, orig_stamp in list(turn_edits.items()):
        if time.monotonic() > stop_deadline:
            break
        abs_path = os.path.join(root, rel)
        if not os.path.isfile(abs_path):
            pending_updates.append((rel, None))
            inspected_edits.append((rel, orig_stamp))
            continue
        try:
            st = os.stat(abs_path)
            fp = "{}:{}:{}".format(st.st_size, st.st_mtime_ns, mode)
        except OSError:
            continue
        if stop_seen.get(rel) == fp:
            inspected_edits.append((rel, orig_stamp))
            continue

        file_block = []
        file_adv = []

        if rel == ".lucid-writer/claims.csv" and writer_root:
            rc, out = writer_validate_ledger(writer_root, abs_path, deadline=deadline)
            if rc != 0:
                file_block.append("{}: validate_ledger failed ({})".format(rel, out.splitlines()[0] if out else "invalid"))
        else:
            prose, _ = classify_prose(root, abs_path)
            if prose and writer_root:
                rc, issues = writer_lint(writer_root, abs_path, strict=True, deadline=deadline)
                rel_flags = [x for x in issues if x.get("severity") == "release"]
                if rc == 1 or rel_flags:
                    file_block.append("{}: {} release-tier lint flag(s) (e.g. L{}: {})".format(
                        rel, len(rel_flags) or 1,
                        rel_flags[0].get("line", "?") if rel_flags else "?",
                        rel_flags[0].get("message", "unresolved placeholder") if rel_flags else "release flag"))
                elif issues:
                    file_adv.append("{}: {} review/style lint flag(s)".format(rel, len(issues)))

                qrc, qissues = writer_qualifier_check(writer_root, root, rel, abs_path, ledger_path, deadline=deadline)
                q_errs = [x for x in qissues if x.get("severity") == "error"]
                if qrc == 1 or q_errs:
                    file_block.append("{}: missing ledger qualifier(s) ({})".format(
                        rel, q_errs[0].get("match", "") if q_errs else "qualifier_check"))
                elif qissues:
                    file_adv.append("{}: {} dropped heuristic qualifier(s)".format(rel, len(qissues)))
            else:
                code_info = classify_code(root, abs_path)
                if code_info:
                    lang, _, contract = code_info
                    if contract and coder_root:
                        cst = coder_contract_status(coder_root, contract, deadline=deadline)
                        if cst and cst["code"] in (1, 3):
                            file_block.append("{}: contract `{}` is {}".format(
                                rel, os.path.relpath(contract, root), cst["status"]))
                    if lang == "python" and rel.endswith(".py"):
                        r_err = _configured_python_lint(root, abs_path, deadline=deadline)
                        if r_err:
                            file_block.append("{}: {}".format(rel, r_err))
                    elif lang == "r":
                        a_err = _configured_r_lint(root, abs_path, deadline=deadline)
                        if a_err:
                            file_block.append("{}: {}".format(rel, a_err))

        blocking.extend(file_block)
        advisory.extend(file_adv)
        pending_updates.append((rel, fp if (file_block or file_adv) else None))
        inspected_edits.append((rel, orig_stamp))

    def commit_seen():
        def _apply(cur):
            cb = _session_bucket(cur, sid)
            cstop = cb.setdefault("stop_seen", {})
            for k, v in pending_updates:
                if v is None:
                    cstop.pop(k, None)
                else:
                    cstop[k] = v
            cturn = cb.get("turn_edits")
            if isinstance(cturn, dict):
                for k, orig_stamp in inspected_edits:
                    if cturn.get(k) == orig_stamp:
                        cturn.pop(k, None)
        _update_seen(root, _apply)

    if after is not None:
        after.append(commit_seen)
    elif pending_updates or inspected_edits:
        commit_seen()

    if blocking and mode == "block" and not stop_active:
        reason = (
            "lucid-lab companions: " + "; ".join(blocking)
            + ' Load `lucid-writer` (for prose/ledgers) or `lucid-coder` (for code/contracts) to resolve these, '
            + 'or ask the user (the user can set "companions": "warn" in .lucid-lab/gate.json).'
        )
        out = {"decision": "block", "reason": reason}
        if card_line:
            out["systemMessage"] = card_line
        return out

    notes = [x for x in ([card_line] + blocking + advisory) if x]
    if not notes:
        return {}
    return {"systemMessage": "\n".join(notes)}


def handle_event(action, event, root, after=None, deadline=None):
    """Dispatch one companion lifecycle event; fails open ({}) on disabled mode or missing root."""
    if not root or companions_mode(root) == "off":
        return {}
    import mode as mode_mod
    sid = event.get("session_id") if isinstance(event, dict) else None
    cwd = event.get("cwd") if isinstance(event, dict) else None
    if mode_mod.is_ungated(root, sid, cwd):
        return {}
    mode = companions_mode(root)
    host = event.get("host") if isinstance(event, dict) else None
    import lucid_coder
    import lucid_writer
    coder_root = lucid_coder.root(host)
    writer_root = lucid_writer.root(host)

    if action == "start":
        return _on_start(root, event, coder_root, writer_root, deadline=deadline)
    if action == "prompt":
        return _on_prompt(root, event, coder_root, writer_root, deadline=deadline)
    if action == "tool":
        return _on_tool(root, event, mode, coder_root, writer_root, deadline=deadline)
    if action == "post":
        return _on_post(root, event, coder_root, writer_root, deadline=deadline)
    if action == "stop":
        return _on_stop(root, event, mode, coder_root, writer_root, after=after, deadline=deadline)
    return {}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    host = None
    if "--host" in argv:
        idx = argv.index("--host")
        if idx + 1 < len(argv):
            host = argv[idx + 1]
            del argv[idx:idx + 2]
    action = argv[0] if argv else ""
    if action not in ("start", "prompt", "tool", "post", "stop"):
        return 0
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            return 0
        import runtime
        norm = runtime.normalize_event(payload, host=host, action=action)
        cwd = norm.get("cwd") or runtime.safe_cwd()
        root = runtime.find_gate_root(cwd, norm)
        if not root:
            return 0
        after = []
        reply = handle_event(action, norm, root, after=after)
        if reply:
            print(json.dumps(reply))
            sys.stdout.flush()
        for fn in after:
            try:
                fn()
            except Exception:
                pass
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
