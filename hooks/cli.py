"""Unified CLI entrypoint (`hooks/ll <subcommand> [args...]`) for Lucid Lab.

Standardizes invocation across all hosts and skills, auto-resolves
`--plugin-root`, and prints clear subcommand help. Stdlib only; Python 3.12+.
"""

import os
import runpy
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


COMMANDS = {
    "init": ("Initialize gate.json, presets, linters, or --diagnose", "skills/init/scripts/gate_init.py"),
    "migrate": ("Migrate a mycelium and/or mycelium-extra repo to lucid-lab", "skills/init/scripts/migrate.py"),
    "verify": ("Verify runs against an approved plan, or audit a manuscript", "skills/verify/scripts/verify.py"),
    "track-changes": ("Show changes and analysis journal vs the approved plan", "skills/track-changes/scripts/track_changes.py"),
    "new-analysis": ("Scaffold a new analysis folder with stubs and Snakefile", "skills/new-analysis/scripts/new_analysis.py"),
    "contract": ("Check data-contract assumptions against a table or H5AD", "skills/data-contract-check/scripts/data_contract_check.py"),
    "report": ("Sync or check Quarto/HTML analysis reports and artifacts", "skills/report/scripts/analysis_report.py"),
    "iterate": ("Manage an experiment tree (add, run, answer, freeze-evaluator)", "skills/iterate/scripts/tree.py"),
    "handoff": ("Manage handoff-resume marker or stage cold-reader test", "hooks/resume_run.py"),
    "goal": ("Manage gated /goal execution contracts", "hooks/goal_bridge.py"),
    "mode": ("Inspect active lucid-lab mode (mindful or explore) and host capabilities", "hooks/mode.py"),
    "decide": ("Append an impactful decision, pilot test, improvisation, or drift row to logs/decisions.tsv", "skills/verify/scripts/decision_log.py"),
    "ideas": ("Capture or manage ideas in todo/TODO_REGISTRY.md", "skills/ideas/scripts/capture.py"),
    "review-packet": ("Prepare, preview, or verify a plan-review packet", "skills/plan-review/scripts/review_packet.py"),
    "diagnose": ("Diff output tables or inspect directory structure", "skills/diagnose-result/scripts/diff_tables.py"),
    "decisions": ("Scan .living/decisions.md for unresolved or binding threads", "skills/decision-status/scripts/decision_threads.py"),
    "sbatch": ("Wrap loop/array sbatch submissions into per-step receipts linked to sacct", "hooks/sbatch_wrap.py"),
    "where": ("Print the orientation card for the current analysis or skills list", None),
}


def usage():
    lines = ["usage: ll <command> [args...]", "", "commands:"]
    for name, (desc, _) in COMMANDS.items():
        lines.append("  {:16s} {}".format(name, desc))
    return "\n".join(lines) + "\n"


def run_where(args):
    if "--skills" in args or "skills" in args[:1]:
        script = os.path.join(REPO, "skills", "where", "scripts", "make_router_table.py")
        cleaned = [a for a in args if a not in ("--skills", "skills")]
        return _run_script(script, ["--repo", REPO] + cleaned)  # a typed --repo comes last and wins
    import runtime
    import whereami
    cwd = runtime.safe_cwd()
    root = runtime.find_gate_root(cwd) or runtime.find_project_root(cwd) or cwd
    mode = None
    if "--short" in args or "short" in args:
        mode = "short"
    elif "--all" in args or "all" in args:
        mode = "all"
    cfg = {}
    has_gate = os.path.isfile(os.path.join(root, ".lucid-lab", "gate.json"))
    if has_gate:
        import gate
        try:
            cfg = gate.load_config(root)
        except Exception:
            cfg = {}
    print(whereami.answer(root, cwd, mode, runtime.resolve_session_id(), cfg, write=has_gate))
    return 0


def _run_script(rel_or_abs, args):
    path = rel_or_abs if os.path.isabs(rel_or_abs) else os.path.join(REPO, rel_or_abs)
    if not os.path.isfile(path):
        sys.stderr.write("ll: script not found: {}\n".format(path))
        return 2
    saved = sys.argv
    try:
        sys.argv = [path] + list(args)
        ns = runpy.run_path(path, run_name="__main__")
        return 0
    except SystemExit as exc:
        code = exc.code
        if code is None or isinstance(code, int):
            return code or 0
        sys.stderr.write("{}\n".format(code))  # sys.exit("message"): print it, as the interpreter would
        return 1
    finally:
        sys.argv = saved


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        sys.stdout.write(usage())
        return 0
    cmd, rest = argv[0], list(argv[1:])
    if cmd not in COMMANDS:
        sys.stderr.write("ll: unknown command {!r}\n{}".format(cmd, usage()))
        return 2
    if cmd == "where":
        return run_where(rest)
    if cmd == "report" and rest[:1] == ["--check-artifact"]:
        return _run_script("skills/report/scripts/artifact_check.py", rest[1:])
    if cmd == "handoff" and rest[:1] == ["test"]:
        return _run_script("skills/handoff/scripts/stage_cold_reader.py", rest[1:])
    if cmd == "diagnose" and rest[:1] == ["structure"]:
        return _run_script("skills/diagnose-result/scripts/scan_structure.py", rest[1:])
    return _run_script(COMMANDS[cmd][1], rest)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
