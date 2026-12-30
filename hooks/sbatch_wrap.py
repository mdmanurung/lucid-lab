"""Wrap loop and array `sbatch` submissions into per-step receipts linked to `sacct` outcomes.

Usage:
    ll sbatch --plan <hash> --targets step1.sh step2.sh [--sbatch-args ...]
    ll sbatch --plan <hash> --array 1-4 -- script.sh
    ll sbatch --plan <hash> --items s1,s2,s3 -- script.sh --sample {item}
    ll sbatch status <job_id> [<job_id> ...] [--sacct PATH] [--json]

Each submitted target or array task produces its own `lucid-lab.receipt.v1` record in
`.lucid-lab/receipts.jsonl` with a distinct `job_id` (e.g. `12345_1`, `12345_2` for arrays)
so `verify` can attribute `sacct` outcomes per step. Stdlib-only; Python 3.12+.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

EXIT_CONFLICT = "COMPLETED_NONZERO_EXIT"
EXIT_UNREADABLE = "COMPLETED_UNREADABLE_EXIT"
JOB_ID_RE = re.compile(r"Submitted batch job\s+(\d+)")
PARSABLE_JOB_RE = re.compile(r"^\s*(\d+)(?:;[^\s]+)?\s*$")
ARRAY_FLAG_RE = re.compile(r"^(?:--array=|-a=)(.+)$")
MAX_ARRAY_EXPAND = 10000


def expand_array_spec(spec):
    """Expand a Slurm `--array` specification (e.g. `1-4`, `0-6:2`, `1,3,5`, `1-10%2`) into sorted task IDs."""
    if not isinstance(spec, str) or not spec.strip():
        raise ValueError("empty array spec")
    body = spec.strip().split("%", 1)[0].strip()
    if not body:
        raise ValueError("invalid array spec: {!r}".format(spec))
    tasks = []
    seen = set()
    for part in body.split(","):
        part = part.strip()
        if not part:
            raise ValueError("empty segment in array spec: {!r}".format(spec))
        step = 1
        if ":" in part:
            range_part, step_str = part.split(":", 1)
            try:
                step = int(step_str)
            except ValueError:
                raise ValueError("invalid array step in {!r}".format(spec))
            if step <= 0:
                raise ValueError("array step must be positive in {!r}".format(spec))
        else:
            range_part = part
        if "-" in range_part:
            lo_str, hi_str = range_part.split("-", 1)
            try:
                lo, hi = int(lo_str), int(hi_str)
            except ValueError:
                raise ValueError("invalid array range in {!r}".format(spec))
            if lo < 0 or hi < lo:
                raise ValueError("invalid array bounds in {!r}".format(spec))
            vals = range(lo, hi + 1, step)
        else:
            try:
                val = int(range_part)
            except ValueError:
                raise ValueError("invalid array index in {!r}".format(spec))
            if val < 0:
                raise ValueError("negative array index in {!r}".format(spec))
            vals = (val,)
        for v in vals:
            if v not in seen:
                seen.add(v)
                tasks.append(v)
            if len(tasks) > MAX_ARRAY_EXPAND:
                raise ValueError("array spec expands to more than {} tasks".format(MAX_ARRAY_EXPAND))
    if not tasks:
        raise ValueError("array spec produced no tasks: {!r}".format(spec))
    return tasks


def extract_array_spec(sbatch_args):
    """Find `--array` / `-a` inside `sbatch_args` if present; returns the spec string or None."""
    args = list(sbatch_args or [])
    for idx, tok in enumerate(args):
        m = ARRAY_FLAG_RE.match(tok)
        if m:
            return m.group(1)
        if tok in ("--array", "-a") and idx + 1 < len(args):
            return args[idx + 1]
    return None


def parse_sbatch_job_id(stdout):
    """Extract the Slurm job ID from `sbatch` stdout (standard or `--parsable`), or None."""
    text = str(stdout or "")
    m = JOB_ID_RE.search(text)
    if m:
        return m.group(1)
    for line in text.splitlines():
        pm = PARSABLE_JOB_RE.match(line)
        if pm:
            return pm.group(1)
    return None


def exit_conflict(state, code):
    """Match verify.py's rule: COMPLETED with non-zero ExitCode is COMPLETED_NONZERO_EXIT."""
    if state != "COMPLETED" or not (code or "").strip():
        return state
    m = re.match(r"^(\d+):(\d+)$", code.strip())
    if not m:
        return EXIT_UNREADABLE
    return state if m.group(1) == m.group(2) == "0" else EXIT_CONFLICT


def _default_runner(argv, cwd=None):
    proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def query_sacct(job_ids, sacct="sacct", runner=None, since=None):
    """Query `sacct` for one or more job IDs (including array tasks like `12345_1`).

    Returns `{job_id: {"state": str, "exit_code": str|None, "start": str|None, "end": str|None}}`.
    """
    ids = [str(j).strip() for j in (job_ids or []) if str(j).strip()]
    if not ids:
        return {}
    run = runner or _default_runner
    argv = [sacct, "-j", ",".join(ids), "-n", "-P", "-X", "-o", "JobID,State,ExitCode,Start,End"]
    if since:
        argv += ["-S", time.strftime("%Y-%m-%d", time.localtime(since))]
    try:
        rc, out, _ = run(argv, None)
    except OSError:
        return {jid: {"state": "UNKNOWN", "exit_code": None, "start": None, "end": None} for jid in ids}
    if rc != 0:
        return {jid: {"state": "UNKNOWN", "exit_code": None, "start": None, "end": None} for jid in ids}
    parsed = {}
    for line in (out or "").splitlines():
        parts = line.split("|")
        if len(parts) < 5:
            continue
        raw_id = parts[0].strip()
        base_id = raw_id.split(".", 1)[0]
        state = parts[1].split()[0] if parts[1].strip() else "UNKNOWN"
        code = parts[2].strip() or None
        state = exit_conflict(state, code or "")
        entry = {"state": state, "exit_code": code, "start": parts[3].strip() or None, "end": parts[4].strip() or None}
        parsed[raw_id] = entry
        parsed.setdefault(base_id, entry)
    result = {}
    for jid in ids:
        if jid in parsed:
            result[jid] = parsed[jid]
        else:
            result[jid] = {"state": "NOT_FOUND", "exit_code": None, "start": None, "end": None}
    return result


def _repo_rel(root, path, cwd):
    if not path:
        return None
    full = os.path.normpath(path if os.path.isabs(path) else os.path.join(cwd, path))
    try:
        rel = os.path.relpath(full, root)
    except ValueError:
        return path
    return path if rel.startswith("..") else rel.replace(os.sep, "/")


def _fingerprint_script(root, rel):
    if not rel:
        return None
    full = os.path.join(root, rel) if not os.path.isabs(rel) else rel
    if not os.path.isfile(full):
        return None
    try:
        st = os.stat(full)
        h = hashlib.sha256()
        with open(full, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                h.update(chunk)
        return {"path": rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": h.hexdigest()}
    except OSError:
        return None


def _script_paths_from_argv(root, argv, cwd):
    """Identify target script paths in an sbatch argument list."""
    found = []
    skip_next = False
    value_flags = {"-J", "--job-name", "-o", "--output", "-e", "--error", "-p", "--partition",
                   "-t", "--time", "-c", "--cpus-per-task", "-n", "--ntasks", "-N", "--nodes",
                   "--mem", "--mem-per-cpu", "-A", "--account", "-a", "--array", "-d", "--dependency",
                   "-D", "--chdir", "--export", "--wrap", "-w", "--nodelist", "--gres"}
    for tok in argv:
        if skip_next:
            skip_next = False
            continue
        if tok in value_flags:
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        full = tok if os.path.isabs(tok) else os.path.join(cwd, tok)
        if os.path.isfile(full) or re.search(r"\.(?:sh|bash|py|R|r|sbatch|slurm)$", tok):
            rel = _repo_rel(root, tok, cwd)
            if rel and rel not in found:
                found.append(rel)
    return found


def expand_steps(targets=None, items=None, array_spec=None, sbatch_args=None, sbatch="sbatch"):
    """Build concrete sbatch step specs from loop targets, `--items`, or `--array`.

    Returns a list of dicts: `{"label", "argv", "command", "array_tasks", "item", "target"}`.
    """
    base_args = list(sbatch_args or [])
    if base_args and base_args[0] == "--":
        base_args = base_args[1:]
    if base_args and os.path.basename(base_args[0]) == "sbatch":
        base_args = base_args[1:]

    effective_array = array_spec or extract_array_spec(base_args)
    array_tasks = expand_array_spec(effective_array) if effective_array else []

    if array_spec and extract_array_spec(base_args) is None:
        base_args = ["--array={}".format(array_spec)] + base_args

    steps = []
    if targets:
        for target in targets:
            argv = [sbatch] + list(base_args) + [target]
            steps.append({
                "label": target,
                "argv": argv,
                "command": shlex.join(argv),
                "array_tasks": array_tasks,
                "item": None,
                "target": target,
            })
    elif items:
        for item in items:
            replaced = [tok.replace("{item}", item).replace("{target}", item) for tok in base_args]
            if replaced == base_args:
                replaced = list(base_args) + [item]
            argv = [sbatch] + replaced
            steps.append({
                "label": item,
                "argv": argv,
                "command": shlex.join(argv),
                "array_tasks": array_tasks,
                "item": item,
                "target": None,
            })
    else:
        if not base_args:
            raise ValueError("no targets, items, or sbatch arguments provided")
        argv = [sbatch] + base_args
        steps.append({
            "label": base_args[-1],
            "argv": argv,
            "command": shlex.join(argv),
            "array_tasks": array_tasks,
            "item": None,
            "target": None,
        })
    return steps


def _resolve_session_id():
    for key in ("LL_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        val = os.environ.get(key)
        if val:
            return val
    return None


def _find_root(cwd):
    cur = os.path.abspath(cwd or ".")
    while True:
        if os.path.isdir(os.path.join(cur, ".lucid-lab")) or os.path.isdir(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.abspath(cwd or ".")
        cur = parent


def build_receipt(root, cwd, command, paths, plan_hash, session_id, exit_status, job_id=None,
                  array_parent_job_id=None, array_task_id=None, step_item=None,
                  sacct_info=None, explore=False, ts=None):
    """Build one `lucid-lab.receipt.v1` record compatible with `verify.py`."""
    now = time.time() if ts is None else ts
    rec = {
        "schema": "lucid-lab.receipt.v1",
        "ts": now,
        "session_id": session_id,
        "cwd": _repo_rel(root, cwd, root) or ".",
        "command": command,
        "kind": "sbatch",
        "paths": list(paths),
        "explore": bool(explore),
        "plans": [plan_hash] if plan_hash else [],
        "pins": {},
        "pins_checked": False,
        "launch_match": "matched",
        "attempt_id": uuid.uuid4().hex[:16],
        "started": now,
        "exit_status": exit_status,
        "exit_source": "sbatch_wrap",
        "outputs_observation": "skipped: job submission (outputs are written after the call returns)",
    }
    if job_id is not None:
        rec["job_id"] = str(job_id)
    if array_parent_job_id is not None:
        rec["array_parent_job_id"] = str(array_parent_job_id)
    if array_task_id is not None:
        rec["array_task_id"] = str(array_task_id)
    if step_item is not None:
        rec["step_item"] = str(step_item)
    if sacct_info:
        rec["sacct_state"] = sacct_info.get("state")
        if sacct_info.get("exit_code") is not None:
            rec["sacct_exit_code"] = sacct_info.get("exit_code")
    if paths:
        fp = _fingerprint_script(root, paths[0])
        if fp:
            rec["script"] = fp
    return rec


def append_receipts(path, receipts):
    """Append JSONL receipt records to `path`."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        for rec in receipts:
            handle.write(json.dumps(rec, sort_keys=True) + "\n")


def submit_steps(root, steps, plan_hash=None, session_id=None, sbatch="sbatch", sacct="sacct",
                 poll_sacct=False, dry_run=False, runner=None, receipts_path=None, cwd=None, explore=False):
    """Submit expanded sbatch steps, expand array tasks into per-step receipts, and optionally query sacct."""
    work = os.path.abspath(cwd or root)
    run = runner or _default_runner
    sid = session_id if session_id is not None else _resolve_session_id()
    receipts = []
    submitted_ids = []
    errors = []

    for step in steps:
        paths = _script_paths_from_argv(root, step["argv"][1:], work)
        if step.get("target"):
            rel_t = _repo_rel(root, step["target"], work)
            if rel_t and rel_t not in paths:
                paths.insert(0, rel_t)
        if dry_run:
            if step["array_tasks"]:
                for tid in step["array_tasks"]:
                    receipts.append({
                        "dry_run": True, "command": step["command"], "paths": paths,
                        "array_task_id": str(tid), "step_item": step.get("item"),
                    })
            else:
                receipts.append({
                    "dry_run": True, "command": step["command"], "paths": paths,
                    "step_item": step.get("item"),
                })
            continue

        try:
            rc, out, err = run(step["argv"], work)
        except OSError as exc:
            rc, out, err = 127, "", str(exc)
        job_id = parse_sbatch_job_id(out) if rc == 0 else None
        if rc != 0:
            errors.append("{}: exit {} ({})".format(step["label"], rc, (err or out).strip()[:160]))
        if job_id and step["array_tasks"]:
            for tid in step["array_tasks"]:
                task_jid = "{}_{}".format(job_id, tid)
                submitted_ids.append(task_jid)
                receipts.append(build_receipt(
                    root, work, step["command"], paths, plan_hash, sid, rc,
                    job_id=task_jid, array_parent_job_id=job_id, array_task_id=tid,
                    step_item=step.get("item"), explore=explore,
                ))
        else:
            if job_id:
                submitted_ids.append(job_id)
            receipts.append(build_receipt(
                root, work, step["command"], paths, plan_hash, sid, rc,
                job_id=job_id, step_item=step.get("item"), explore=explore,
            ))

    sacct_outcomes = {}
    if poll_sacct and submitted_ids and not dry_run:
        sacct_outcomes = query_sacct(submitted_ids, sacct=sacct, runner=run)
        for rec in receipts:
            jid = rec.get("job_id")
            if jid and jid in sacct_outcomes:
                rec["sacct_state"] = sacct_outcomes[jid]["state"]
                if sacct_outcomes[jid].get("exit_code") is not None:
                    rec["sacct_exit_code"] = sacct_outcomes[jid]["exit_code"]

    written_path = None
    if not dry_run and receipts:
        target_path = receipts_path
        if target_path is None and os.path.isdir(os.path.join(root, ".lucid-lab")):
            target_path = os.path.join(root, ".lucid-lab", "receipts.jsonl")
        if target_path:
            append_receipts(target_path, receipts)
            written_path = target_path

    return {
        "steps": len(steps),
        "receipts": receipts,
        "job_ids": submitted_ids,
        "sacct": sacct_outcomes,
        "receipts_path": written_path,
        "errors": errors,
        "dry_run": dry_run,
    }


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "status":
        p = argparse.ArgumentParser(prog="ll sbatch status")
        p.add_argument("job_ids", nargs="+", help="Slurm job IDs or array task IDs (e.g. 12345_1)")
        p.add_argument("--sacct", default="sacct")
        p.add_argument("--json", action="store_true")
        ns = p.parse_args(args[1:])
        outcomes = query_sacct(ns.job_ids, sacct=ns.sacct)
        if ns.json:
            print(json.dumps(outcomes, indent=1, sort_keys=True))
        else:
            for jid, info in outcomes.items():
                print("{}\t{}\t{}".format(jid, info["state"], info.get("exit_code") or "-"))
        return 0

    # Split at `--` so arbitrary sbatch flags pass through cleanly.
    if "--" in args:
        cut = args.index("--")
        own_args, passthrough = args[:cut], args[cut + 1:]
    else:
        own_args, passthrough = args, []

    parser = argparse.ArgumentParser(prog="ll sbatch",
                                     description="Expand loop/array sbatch targets into per-step receipts linked to sacct.")
    parser.add_argument("--repo", "--root", dest="repo", default=None)
    parser.add_argument("--plan", dest="plan_hash", default=None, help="Approved 8-char plan hash to credit")
    parser.add_argument("--targets", nargs="+", default=None, help="Script targets to submit one sbatch per target")
    parser.add_argument("--items", default=None,
                        help="Comma-separated items to expand `{item}` in the sbatch command")
    parser.add_argument("--array", dest="array_spec", default=None,
                        help="Slurm --array spec (e.g. 1-4, 0-6:2) to expand into per-task receipts")
    parser.add_argument("--sbatch", default="sbatch", help="Path to sbatch binary (mockable)")
    parser.add_argument("--sacct", default="sacct", help="Path to sacct binary (mockable)")
    parser.add_argument("--poll", action="store_true", help="Query sacct immediately after submission")
    parser.add_argument("--dry-run", action="store_true", help="Expand targets/array without submitting or writing receipts")
    parser.add_argument("--explore", action="store_true", help="Mark receipts as explore runs")
    parser.add_argument("--receipts", dest="receipts_path", default=None, help="Override receipts.jsonl path")
    parser.add_argument("--session", default=None, help="Override session ID")
    parser.add_argument("--json", action="store_true")
    ns, extra = parser.parse_known_args(own_args)
    sbatch_args = extra + passthrough

    if ns.plan_hash and not re.fullmatch(r"[0-9a-f]{8}", ns.plan_hash):
        sys.stderr.write("ll sbatch: --plan must be an 8-character hex hash.\n")
        return 2
    items = [x.strip() for x in ns.items.split(",") if x.strip()] if ns.items else None
    try:
        steps = expand_steps(targets=ns.targets, items=items, array_spec=ns.array_spec,
                             sbatch_args=sbatch_args, sbatch=ns.sbatch)
    except ValueError as exc:
        sys.stderr.write("ll sbatch: {}\n".format(exc))
        return 2

    cwd = os.getcwd()
    root = os.path.abspath(ns.repo) if ns.repo else _find_root(cwd)
    res = submit_steps(
        root, steps, plan_hash=ns.plan_hash, session_id=ns.session, sbatch=ns.sbatch,
        sacct=ns.sacct, poll_sacct=ns.poll, dry_run=ns.dry_run, receipts_path=ns.receipts_path,
        cwd=cwd, explore=ns.explore,
    )
    if ns.json:
        print(json.dumps(res, indent=1, sort_keys=True))
    else:
        for rec in res["receipts"]:
            if res["dry_run"]:
                task = " [task {}]".format(rec["array_task_id"]) if rec.get("array_task_id") else ""
                print("[dry-run]{} {}".format(task, rec["command"]))
            else:
                jid = rec.get("job_id") or "no-job-id"
                state = " ({})".format(rec["sacct_state"]) if rec.get("sacct_state") else ""
                print("job {}{}: {}".format(jid, state, rec["command"]))
        if res["receipts_path"]:
            print("recorded {} receipt(s) in {}".format(len(res["receipts"]), res["receipts_path"]))
        for err in res["errors"]:
            sys.stderr.write("ll sbatch: {}\n".format(err))
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
