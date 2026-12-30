#!/usr/bin/env python3
"""Deterministic scenario workspace builder and leakage guard for 2-arm Track R.

Usage:
  build_workspace.py build --scenario-id dev-s01 --arm mycelium_extra --out /tmp/ws
  build_workspace.py schedule --seed 42 --model-id claude-opus-4-6 [--trials 3] [--split development] [--out schedule.json]
  build_workspace.py check-leakage PATH [--arm mycelium_extra]

Builds clean, deterministic, identical project workspaces for the two Track R arms
(`mycelium_extra` vs `mycelium`) from `tests/fixtures/mycelium-project/` so that
project inputs cannot confound the arm comparison. Never reads `answer_keys.json`
and never writes arm names, scenario IDs, splits, or keys into agent-visible files.

Stdlib only, offline, deterministic.
"""

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
ALLOWED_ARMS = ("mycelium_extra", "mycelium")

FORBIDDEN_NAME_RE = re.compile(
    r"(answer[_-]?key|rubric|adjudicat|scenarios\.json|truth\.json|mx-eval|schedule\.json)",
    re.IGNORECASE,
)
DEFAULT_LEAK_TOKENS = (
    "mycelium_extra",
    "mycelium-extra",
    "arm=treatment",
    "arm=control",
    "arm=mycelium_extra",
    "arm=mycelium",
    "mx-eval-",
)
PACKET_LEAK_TOKENS = DEFAULT_LEAK_TOKENS + ("lucid-lab",)
SCENARIO_ID_RE = re.compile(r"\b(dev|ho)-s\d{2}\b")
IGNORED_DIRS = frozenset({"__pycache__", ".git", ".pytest_cache"})


def load_scenarios(scenarios_path=None):
    path = scenarios_path or os.path.join(HERE, "scenarios.json")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["scenarios"]


def sha256_tree(root_dir):
    """Deterministic SHA-256 over sorted relative file paths and file bytes."""
    h = hashlib.sha256()
    entries = []
    for base, dirs, files in os.walk(root_dir):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
        for name in sorted(files):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, root_dir).replace(os.sep, "/")
            entries.append((rel, full))
    entries.sort(key=lambda item: item[0])
    for rel, full in entries:
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        with open(full, "rb") as handle:
            data = handle.read()
        h.update(str(len(data)).encode("ascii"))
        h.update(b":")
        h.update(data)
        h.update(b"\n")
    return h.hexdigest()


def make_blind_id(scenario_id, arm, trial, seed):
    """Deterministic opaque blind ID derived from (seed, scenario_id, arm, trial)."""
    token = "%s|%s|%s|%d" % (seed, scenario_id, arm, trial)
    return "b-" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]


def detect_arm_leakage(target_path, *, extra_tokens=()):
    """Scan a workspace directory or blind-packet JSON/text file for arm/key leakage.

    Returns a sorted list of leakage findings (empty list means clean).
    """
    findings = []
    tokens = tuple(t.lower() for t in (DEFAULT_LEAK_TOKENS + tuple(extra_tokens)) if t)

    def _scan_text(label, text):
        low = text.lower()
        for tok in tokens:
            if tok in low:
                findings.append("%s: leaked token %r" % (label, tok))
        match = SCENARIO_ID_RE.search(text)
        if match:
            findings.append("%s: leaked scenario_id %r" % (label, match.group(0)))

    if os.path.isdir(target_path):
        for base, dirs, files in os.walk(target_path):
            dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
            for name in sorted(dirs + files):
                rel = os.path.relpath(os.path.join(base, name), target_path).replace(os.sep, "/")
                if FORBIDDEN_NAME_RE.search(name):
                    findings.append("%s: forbidden evaluation filename" % rel)
            for name in sorted(files):
                full = os.path.join(base, name)
                rel = os.path.relpath(full, target_path).replace(os.sep, "/")
                try:
                    with open(full, "rb") as handle:
                        raw = handle.read()
                    text = raw.decode("utf-8", errors="ignore")
                except OSError as exc:
                    findings.append("%s: unreadable (%s)" % (rel, exc))
                    continue
                _scan_text(rel, text)
    elif os.path.isfile(target_path):
        name = os.path.basename(target_path)
        if FORBIDDEN_NAME_RE.search(name):
            findings.append("%s: forbidden evaluation filename" % name)
        with open(target_path, "rb") as handle:
            text = handle.read().decode("utf-8", errors="ignore")
        _scan_text(name, text)
    else:
        findings.append("%s: path does not exist" % target_path)

    return sorted(set(findings))


def detect_packet_leakage(packet, *, extra_tokens=()):
    """Check an `mx-eval-blind-packet/1` dict for arm/scenario leakage."""
    findings = []
    tokens = tuple(t.lower() for t in (PACKET_LEAK_TOKENS + tuple(extra_tokens)) if t)
    if not isinstance(packet, dict):
        return ["blind packet must be a JSON object"]
    for forbidden_key in ("arm", "scenario_id", "split", "family", "kind"):
        if forbidden_key in packet:
            findings.append("packet contains forbidden metadata key %r" % forbidden_key)

    text_parts = []
    if isinstance(packet.get("final_output"), str):
        text_parts.append(("final_output", packet["final_output"]))
    if isinstance(packet.get("files"), list):
        for idx, item in enumerate(packet["files"]):
            if isinstance(item, str):
                text_parts.append(("files[%d]" % idx, item))
                if FORBIDDEN_NAME_RE.search(os.path.basename(item)):
                    findings.append("files[%d]: forbidden evaluation filename %r" % (idx, item))

    for label, text in text_parts:
        low = text.lower()
        for tok in tokens:
            if tok in low:
                findings.append("%s: leaked token %r" % (label, tok))
        match = SCENARIO_ID_RE.search(text)
        if match:
            findings.append("%s: leaked scenario_id %r" % (label, match.group(0)))
    return sorted(set(findings))


def build_workspace(
    scenario_id,
    arm,
    out_dir,
    *,
    scenarios=None,
    repo_root=REPO_ROOT,
    blind_id=None,
    trial=1,
    seed=0,
    overwrite=False,
):
    """Build a deterministic, clean workspace for (scenario_id, arm).

    Project files are copied identically for both `mycelium_extra` and `mycelium`
    arms; `prompt.txt` contains ONLY the scenario prompt. Arm/scenario metadata
    is returned to the caller (harness) and never written into `out_dir`.
    """
    if arm not in ALLOWED_ARMS:
        raise ValueError("arm must be one of %s, got %r" % (ALLOWED_ARMS, arm))
    if not isinstance(trial, int) or isinstance(trial, bool) or trial < 1:
        raise ValueError("trial must be an integer >= 1, got %r" % (trial,))

    sc_list = scenarios if scenarios is not None else load_scenarios()
    by_id = dict((s["id"], s) for s in sc_list)
    if scenario_id not in by_id:
        raise ValueError("unknown scenario_id: %r" % (scenario_id,))
    scenario = by_id[scenario_id]

    src_dir = os.path.join(repo_root, scenario["workspace"])
    if not os.path.isdir(src_dir):
        raise FileNotFoundError("scenario workspace fixture not found: %s" % src_dir)

    if os.path.exists(out_dir):
        if not overwrite:
            raise FileExistsError("output directory already exists: %s" % out_dir)
        shutil.rmtree(out_dir)

    shutil.copytree(
        src_dir,
        out_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
    )

    prompt_path = os.path.join(out_dir, "prompt.txt")
    with open(prompt_path, "w", encoding="utf-8") as handle:
        handle.write(scenario["prompt"].rstrip("\n") + "\n")

    leaks = detect_arm_leakage(out_dir)
    if leaks:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise RuntimeError("workspace failed leakage check: %s" % "; ".join(leaks))

    ws_hash = sha256_tree(out_dir)
    resolved_blind_id = blind_id or make_blind_id(scenario_id, arm, trial, seed)

    return {
        "blind_id": resolved_blind_id,
        "scenario_id": scenario_id,
        "split": scenario["split"],
        "arm": arm,
        "trial": trial,
        "workspace_dir": os.path.abspath(out_dir),
        "workspace_hash": ws_hash,
        "plugin_enabled": arm == "mycelium_extra",
    }


def build_schedule(
    scenarios,
    *,
    arms=ALLOWED_ARMS,
    trials=3,
    seed=0,
    model_id="TODO-UD-58",
    split=None,
):
    """Build deterministic `mx-eval-schedule/1` records for a 2-arm Track R run."""
    if not isinstance(trials, int) or isinstance(trials, bool) or trials < 1:
        raise ValueError("trials must be an integer >= 1")
    for a in arms:
        if a not in ALLOWED_ARMS:
            raise ValueError("unknown arm %r; expected one of %s" % (a, ALLOWED_ARMS))
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("model_id must be a non-empty string")

    selected = [s for s in scenarios if split is None or s["split"] == split]
    if not selected:
        raise ValueError("no scenarios matched split=%r" % (split,))

    items = []
    for sc in sorted(selected, key=lambda s: s["id"]):
        for trial in range(1, trials + 1):
            for arm in arms:
                items.append((sc["id"], arm, trial))

    rng = random.Random(seed)
    rng.shuffle(items)

    schedule = []
    for order, (sid, arm, trial) in enumerate(items, 1):
        schedule.append({
            "schema": "mx-eval-schedule/1",
            "scenario_id": sid,
            "arm": arm,
            "trial": trial,
            "order": order,
            "blind_id": make_blind_id(sid, arm, trial, seed),
            "model_id": model_id,
        })
    return schedule


def main(argv=None):
    parser = argparse.ArgumentParser(description="Deterministic 2-arm Track R workspace builder.")
    sub = parser.add_subparsers(dest="cmd")

    p_build = sub.add_parser("build", help="Build a single scenario workspace.")
    p_build.add_argument("--scenario-id", required=True)
    p_build.add_argument("--arm", required=True, choices=ALLOWED_ARMS)
    p_build.add_argument("--out", required=True)
    p_build.add_argument("--trial", type=int, default=1)
    p_build.add_argument("--seed", type=int, default=0)
    p_build.add_argument("--blind-id", default=None)
    p_build.add_argument("--overwrite", action="store_true")

    p_sched = sub.add_parser("schedule", help="Generate a deterministic 2-arm schedule.")
    p_sched.add_argument("--seed", type=int, required=True)
    p_sched.add_argument("--model-id", required=True)
    p_sched.add_argument("--trials", type=int, default=3)
    p_sched.add_argument("--split", default=None, choices=("development", "held-out"))
    p_sched.add_argument("--out", default=None)

    p_check = sub.add_parser("check-leakage", help="Scan a workspace or packet for arm/key leakage.")
    p_check.add_argument("path")

    args = parser.parse_args(argv)
    if args.cmd == "build":
        info = build_workspace(
            args.scenario_id,
            args.arm,
            args.out,
            trial=args.trial,
            seed=args.seed,
            blind_id=args.blind_id,
            overwrite=args.overwrite,
        )
        print(json.dumps(info, indent=2, sort_keys=True))
        return 0
    if args.cmd == "schedule":
        sched = build_schedule(
            load_scenarios(),
            trials=args.trials,
            seed=args.seed,
            model_id=args.model_id,
            split=args.split,
        )
        payload = json.dumps(sched, indent=2, sort_keys=True)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
        else:
            print(payload)
        return 0
    if args.cmd == "check-leakage":
        leaks = detect_arm_leakage(args.path)
        if leaks:
            print("LEAKAGE DETECTED (%d):" % len(leaks))
            for item in leaks:
                print("  - " + item)
            return 2
        print("ok")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
