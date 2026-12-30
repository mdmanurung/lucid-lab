#!/usr/bin/env python3
"""Single-source generator and drift checker for Lucid Lab skill & command doc tables.

Usage:
    ./hooks/llpy tests/sync_doc_tables.py --check [--repo DIR]
    ./hooks/llpy tests/sync_doc_tables.py --write [--repo DIR]

Reads live metadata (`name`, `disable-model-invocation`, `description`) from every
`skills/*/SKILL.md` and cross-checks typed commands against hook prompt regexes.
Updates or verifies marker-fenced blocks (`<!-- BEGIN:gen:<id> -->` ...
`<!-- END:gen:<id> -->`) in:
  1. README.md
  2. docs/commands.md
  3. docs/skills.md
  4. docs/concepts/jobs.md
  5. docs/reference/compatibility.md
  6. docs/reference/index.md

To remove or add a skill (e.g. Wave 3 consolidation), update SKILLS below and run
`--write`: all six documentation files stay in sync in one command.

Standard library only; runs on Python 3.12+.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROMPT_FILES = (
    "hooks/gate.py",
    "hooks/prompt_router.py",  # optional (Wave 3 extraction); scanned when present
    "hooks/mode.py",
    "hooks/focus.py",
    "hooks/whereami.py",
)

PRIMARY_VERB_DEFS = (
    ("plan", "Plan", "grill", "`/lucid-lab:grill`",
     "Plan & source every consequential choice (gate on or off)"),
    ("run", "Run", "analyze", "`/lucid-lab:analyze`",
     "Run approved analysis work with conventions and lint"),
    ("verify", "Verify", "verify", "`/lucid-lab:verify`",
     "Check receipts, outputs, and manuscripts; write provenance"),
    ("orient", "Orient", "where", "`where` / `/lucid-lab:where`",
     "Orient, switch focus, and pick a specialist skill"),
)

SKILL_GROUPS = (
    "Planning & scoping",
    "Setup, data & project memory",
    "Execution, checking & iteration",
    "Scientific review & provenance",
    "Orientation, reporting, ideas & learning",
)

# Single metadata registry for all active skills under skills/*/SKILL.md.
# `disable-model-invocation` (user-invoked `(you)` mark), `name`, and `description`
# are read live from each skill's SKILL.md frontmatter.
SKILLS = [
    {
        "name": "grill",
        "primary_verb": "plan",
        "group": "Planning & scoping",
        "modes_note": "(`visual`, `map`, `questionnaire`, `promote explore`)",
        "common_prompt": None,
        "commands_summary": (
            "Turns a task into a sourced, numbered plan and waits for approval; "
            "includes `visual`, `map`, `questionnaire`, and `promote explore` modes."
        ),
        "job": "Decide",
        "jobs_summary": (
            "Quotes your question from what you typed, writes a sourced plan, builds visual decks, "
            "manages analysis maps, formats collaborator questionnaires, and promotes `mode explore` episodes."
        ),
        "ref_one_line": "Turn a task into a sourced plan, visual deck, map, or questionnaire and wait for approval",
        "ref_writes": "`.lucid-lab-artifacts/`, `MAP.md`",
    },
    {
        "name": "plan-review",
        "primary_verb": "plan",
        "group": "Planning & scoping",
        "modes_note": None,
        "common_prompt": ("Run an independent pre-approval plan review", "`/lucid-lab:plan-review`"),
        "commands_summary": (
            "Challenges a plan before approval. `review_packet.py` sends nothing "
            "without your typed `send packet <digest>`."
        ),
        "job": "Decide",
        "jobs_summary": (
            "Challenges a plan before approval. `review_packet.py` sends nothing "
            "without your typed `send packet <digest>`."
        ),
        "ref_one_line": "Independent review of a plan before you approve it",
        "ref_writes": "`.lucid-lab/review-packets/`",
    },
    {
        "name": "data-contract-check",
        "primary_verb": "plan",
        "group": "Planning & scoping",
        "modes_note": None,
        "common_prompt": ("Check data-contract assumptions against a table or H5AD", "`/lucid-lab:data-contract-check`"),
        "commands_summary": "Checks a plan's data assumptions against the sample table or H5AD, read-only.",
        "job": "Decide",
        "jobs_summary": "Checks a plan's data assumptions against the sample table or H5AD, read-only.",
        "ref_one_line": "Test a plan's data assumptions against the sample table",
        "ref_writes": "nothing by default",
    },
    {
        "name": "decision-status",
        "primary_verb": "plan",
        "group": "Planning & scoping",
        "modes_note": "(`glossary`, `research-note`, `--decisions-tsv`)",
        "common_prompt": ("Resolve past decisions, manage `GLOSSARY.md`, or write a research note", "`/lucid-lab:decision-status`"),
        "commands_summary": (
            "Resolves contested `.living/decisions.md` and `logs/decisions.tsv` (`--decisions-tsv`) threads, "
            "maintains `GLOSSARY.md`/`ITERATIONS.md`, and drafts cited research notes."
        ),
        "job": "Decide, Leave a record",
        "jobs_summary": (
            "Resolves which past `.living/decisions.md` or `logs/decisions.tsv` entry binds, "
            "maintains `GLOSSARY.md`/`ITERATIONS.md`, and drafts cited pre-plan research notes."
        ),
        "ref_one_line": "Work out which past decision binds, manage `GLOSSARY.md`, or write a cited note",
        "ref_writes": "`.living/decisions.md`, `GLOSSARY.md`",
    },
    {
        "name": "init",
        "primary_verb": "orient",
        "group": "Setup, data & project memory",
        "modes_note": "(`gate`, `--preset`, `--harness`, `repo`, `wizard`, `migrate`)",
        "common_prompt": ("Enable the gate (`--preset`, `--harness`), set up a repo, build a wizard, or migrate", "`/lucid-lab:init`"),
        "commands_summary": (
            "Turns on the approval gate (`--preset standard|strict|minimal`, `--harness default|supervised|airlock`), "
            "diagnoses installs (`--diagnose`), lays out repos, builds setup wizards, or migrates legacy repos (`hooks/ll migrate`)."
        ),
        "job": "control-only",
        "jobs_summary": (
            "Turns the approval gate on (`--preset`, `--harness`), diagnoses hook/mode/harness state, "
            "lays out new repos, builds cluster setup wizards, or migrates legacy repos."
        ),
        "ref_one_line": "Turn the approval gate on, configure harness defaults, set up a repo, or build a setup wizard",
        "ref_writes": "`.lucid-lab/gate.json`, `.lucid-lab/harness.json`, `.gitignore`, `setup/<topic>.sh`",
    },
    {
        "name": "core",
        "primary_verb": "orient",
        "group": "Setup, data & project memory",
        "modes_note": "(`living-init`, `install-convention`, `crystallize`, `crystallize-findings`, `recall`, `contribute`, `knowledge-init`)",
        "common_prompt": ("Initialize `.living/` project memory or install convention packs", "`/lucid-lab:core living-init`"),
        "commands_summary": (
            "Initializes and maintains `.living/` decisions, learnings, findings, "
            "convention packs, and targeted `recall`."
        ),
        "job": "Stay oriented, Leave a record",
        "jobs_summary": (
            "Initializes and maintains `.living/` decisions, learnings, findings, "
            "conventions, and data lineage."
        ),
        "ref_one_line": "Initialize and maintain `.living/` decisions, learnings, findings, and conventions",
        "ref_writes": "`.living/`, `MYCELIUM.md`, manifests",
    },
    {
        "name": "new-analysis",
        "primary_verb": "plan",
        "group": "Setup, data & project memory",
        "modes_note": None,
        "common_prompt": ("Create an analysis folder", "`/lucid-lab:new-analysis analysis/<name>: <question>`"),
        "commands_summary": (
            "Scaffolds an analysis folder with stubs, plot theme, plan, Snakefile, and `run.sh`."
        ),
        "job": "Leave a record",
        "jobs_summary": "Scaffolds one analysis layout that every skill reads.",
        "ref_one_line": "Scaffold an analysis folder",
        "ref_writes": "the new folder",
    },
    {
        "name": "ingest",
        "primary_verb": "run",
        "group": "Setup, data & project memory",
        "modes_note": None,
        "common_prompt": ("Import raw datasets with metadata and sample-ledger checks", "`/lucid-lab:ingest <dataset>`"),
        "commands_summary": (
            "Imports raw datasets with immutable storage, metadata, sample-ledger checks, "
            "and `DATA_MANIFEST.md` updates."
        ),
        "job": "Leave a record",
        "jobs_summary": (
            "Imports raw datasets with metadata, provenance, schema validation, "
            "and `DATA_MANIFEST.md` updates."
        ),
        "ref_one_line": "Import raw datasets with provenance, validation, and manifest updates",
        "ref_writes": "`data/raw/`, `data/metadata/`, `DATA_MANIFEST.md`",
    },
    {
        "name": "analyze",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": None,
        "common_prompt": None,
        "commands_summary": (
            "Executes approved analyses using registered datasets, installed convention packs, "
            "`scilintr`, Mindful `mode harness` scope, and plot-first evidence."
        ),
        "job": "Decide, Check",
        "jobs_summary": (
            "Runs computational analyses using registered datasets, installed convention packs, "
            "and validation checks."
        ),
        "ref_one_line": "Run analyses using registered datasets, conventions, and validation checks",
        "ref_writes": "analysis outputs, `.living/` logs",
    },
    {
        "name": "explore",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": "(`prototype`, `hillclimb`, `arena`, `figure-it-out`)",
        "common_prompt": (
            "Run ungated pilot experiments, throwaway prototypes, hillclimbing, or blinded arenas (`mode explore`)",
            "`/lucid-lab:explore <goal>`",
        ),
        "commands_summary": (
            "Routes ungated `mode explore` goals to empirical pilot tests, throwaway prototypes, "
            "hillclimbing (`iterate`), or blinded arenas; outputs stay non-reportable until promoted."
        ),
        "job": "Decide, Learn",
        "jobs_summary": (
            "Routes ungated `mode explore` goals to empirical pilot tests, throwaway prototypes, "
            "hillclimbing, or blinded arenas, logging every decision and improvisation for end-of-run feedback."
        ),
        "ref_one_line": "Route ungated `mode explore` goals to empirical pilot tests, prototypes, hillclimbing, or blinded arenas",
        "ref_writes": "`_explore/`, `exp/<slug>`, `logs/decisions.tsv`",
    },
    {
        "name": "goal-run",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": "(bounded `/goal` contract on Antigravity)",
        "common_prompt": ("Run an approved plan hash as a bounded `/goal` contract (Antigravity)", "`/lucid-lab:goal-run <hash>`"),
        "commands_summary": (
            "Runs an approved plan hash as a bounded `/goal` contract on Antigravity with "
            "`L1`–`L4` checks, auto-handoff, and optional SLURM watch."
        ),
        "job": "control-only",
        "jobs_summary": (
            "Runs an approved plan hash as a bounded `/goal` contract with `L1`–`L4` checks, "
            "auto-handoff, and optional SLURM watch."
        ),
        "ref_one_line": "Run an approved plan hash as a bounded `/goal` contract on Antigravity",
        "ref_writes": "`.lucid-lab/goal/<session>.json`",
    },
    {
        "name": "check-first",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": "(`prototype`)",
        "common_prompt": ("Write checks before code, toy prototype, or plot-first evidence", "`/lucid-lab:check-first`"),
        "commands_summary": (
            "Writes known-answer checks before code, prototypes on toy datasets, "
            "and enforces plot-first evidence."
        ),
        "job": "Check, Decide",
        "jobs_summary": (
            "Writes known-answer checks before code, prototypes on toy datasets, "
            "and enforces plot-first evidence for conclusions."
        ),
        "ref_one_line": "Write known-answer checks before code, prototype on toys, enforce plot-first evidence",
        "ref_writes": "a check file or prototype",
    },
    {
        "name": "diagnose-result",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": "(`structure`)",
        "common_prompt": ("Find why a result looks wrong, diff tables, or inspect structure", "`/lucid-lab:diagnose-result`"),
        "commands_summary": (
            "Ranks hypotheses for surprising/failing results, diffs tables, and audits folder layout."
        ),
        "job": "Check, Leave a record",
        "jobs_summary": (
            "Ranks hypotheses for surprising/failing results, diffs tables, "
            "and audits directory structure (`diagnose structure`)."
        ),
        "ref_one_line": "Find why a result looks wrong, diff tables, or audit folder structure",
        "ref_writes": "tagged debug files in a scratch folder, removed after",
    },
    {
        "name": "iterate",
        "primary_verb": "run",
        "group": "Execution, checking & iteration",
        "modes_note": "(`package`, `engine`)",
        "common_prompt": ("Run experiment trees, package check loops, or engine searches", "`/lucid-lab:iterate`"),
        "commands_summary": (
            "Runs experiment trees on one fixed command, package check loops (`check_summary.py`), "
            "or external search engines (`--mode method`)."
        ),
        "job": "Decide, Check",
        "jobs_summary": (
            "Runs experiment trees on one fixed command, package check loops (`check_summary.py`), "
            "or external search engines (`--mode method` adds frozen evaluator)."
        ),
        "ref_one_line": "Run a tree of experiments, package check loop, or engine search",
        "ref_writes": "`plans/tree.jsonl`, `exp/<slug>` git branches",
    },
    {
        "name": "review",
        "primary_verb": "verify",
        "group": "Scientific review & provenance",
        "modes_note": "(`grill`, tripwires)",
        "common_prompt": ("Audit analytical code, statistics, and results before freezing", "`/lucid-lab:review`"),
        "commands_summary": (
            "Audits analytical code, statistical methods, bioinformatics pipelines, "
            "and stated results against output tables, `logs/decisions.tsv`, and seven checklists."
        ),
        "job": "Check",
        "jobs_summary": (
            "Audits analytical code, statistical methods, bioinformatics pipelines, "
            "and stated results against output tables."
        ),
        "ref_one_line": "Audit analytical code, statistics, bioinformatics, and stated results",
        "ref_writes": "`.living/outputs/reviews/`",
    },
    {
        "name": "codex-review",
        "primary_verb": "verify",
        "group": "Scientific review & provenance",
        "modes_note": None,
        "common_prompt": ("Address `@codex` PR review comments across a branch", "`/lucid-lab:codex-review`"),
        "commands_summary": (
            "Addresses `@codex` PR review comments with a branch-wide error-pattern sweep and confirmed reply."
        ),
        "job": "Check",
        "jobs_summary": (
            "Fixes Codex PR review comments with a branch-wide error-pattern sweep and verified reply."
        ),
        "ref_one_line": "Fix Codex PR review findings with a branch-wide error-pattern sweep",
        "ref_writes": "code fixes, branch tests, PR reply",
    },
    {
        "name": "verify",
        "primary_verb": "verify",
        "group": "Scientific review & provenance",
        "modes_note": (
            "(`report`, `write`, `close`, `promote`, `manuscript`, `stale`, `status`, `diff`, "
            "`explore`, `multiplicity`, `runs`, `refs`, `disclose`, `crate`, `reproduce`, `knobs`)"
        ),
        "common_prompt": None,
        "commands_summary": (
            "Checks what ran against the approved plan, assembles explore promotion packets (`verify promote`), "
            "audits manuscripts (`verify manuscript --config <contract>`), and writes provenance (`write`, `close`, `disclose`, `crate`)."
        ),
        "job": "Check, Leave a record",
        "jobs_summary": (
            "Opens with five summary rows, promotes explore episodes (`verify promote`), "
            "audits manuscripts (`verify manuscript`), and writes provenance (`PROVENANCE.md`, `close`, `disclose`, `crate`)."
        ),
        "ref_one_line": "Check what ran against the approved plan, promote explore episodes, audit manuscripts, and record provenance",
        "ref_writes": "`provenance/` on `write` / `close`",
    },
    {
        "name": "track-changes",
        "primary_verb": "verify",
        "group": "Scientific review & provenance",
        "modes_note": None,
        "common_prompt": ("See what changed against the approved plan", "`/lucid-lab:track-changes`"),
        "commands_summary": "Shows what changed against the approved plan, read-only.",
        "job": "Check, Stay oriented",
        "jobs_summary": "Shows what changed against the approved plan (`--explain <item_id>`).",
        "ref_one_line": "Show what changed in one analysis since its approved plan",
        "ref_writes": "`.lucid-lab/track-changes/`, `<analysis>/journal/checkpoints/`",
    },
    {
        "name": "where",
        "primary_verb": "orient",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": "(`focus`, `--skills`, `re-pitch`)",
        "common_prompt": ("Say which analysis this session works on", "type `focus <folder>` or `/lucid-lab:where`"),
        "commands_summary": (
            "Shows the orientation card for one analysis, switches focused folders (`focus`), "
            "prints the skills router (`where --skills`), and re-pitches summaries."
        ),
        "job": "Stay oriented",
        "jobs_summary": (
            "Shows the analysis orientation card, switches focused folders (`focus`), "
            "prints the skills router (`--skills`), and re-pitches summaries."
        ),
        "ref_one_line": "Show an analysis orientation card, focus folder, skills router, or re-pitch",
        "ref_writes": "`.lucid-lab/now/`, `.lucid-lab/focus/`",
    },
    {
        "name": "handoff",
        "primary_verb": "orient",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": "(`resume`, `test`, `bg`)",
        "common_prompt": ("Resume in a fresh session (or arm cross-session handoff)", "`/lucid-lab:handoff`"),
        "commands_summary": (
            "Writes a short `HANDOFF.md`, arms cross-session resume (`handoff request|arm`), "
            "runs cold-reader checks (`handoff test`), and prints `handoff bg`."
        ),
        "job": "Stay oriented, Leave a record",
        "jobs_summary": (
            "Writes a short `HANDOFF.md`, arms cross-session resume (`handoff request|arm`), "
            "and runs cold-reader checks (`handoff test`)."
        ),
        "ref_one_line": "Write `HANDOFF.md` and arm the next session to resume",
        "ref_writes": "`HANDOFF.md`, `.lucid-lab/resume.json`",
    },
    {
        "name": "report",
        "primary_verb": "verify",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": "(`artifact`, claim ledger)",
        "common_prompt": ("Fill Quarto report or generate PDF/HTML report", "`/lucid-lab:report <folder>`"),
        "commands_summary": (
            "Fills the Quarto report after a run (`report artifact` builds a private evaluation page) "
            "or builds LaTeX/HTML reports with claim-ledger checks."
        ),
        "job": "Leave a record",
        "jobs_summary": (
            "Fills the Quarto report (`reports/<name>.qmd`) or routes Mycelium LaTeX/HTML reports "
            "with claim-ledger checks."
        ),
        "ref_one_line": "Fill the scaffolded Quarto report or build a PDF/HTML report",
        "ref_writes": "`reports/<name>.qmd`, one `## Outputs` row",
    },
    {
        "name": "ideas",
        "primary_verb": "orient",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": "(`triage`, `brainstorm`)",
        "common_prompt": ("Park an idea, triage `todo/TODO_REGISTRY.md`, or brainstorm", "`/lucid-lab:ideas <idea>`"),
        "commands_summary": (
            "Parks ideas in `todo/`, triages `todo/TODO_REGISTRY.md`, and brainstorms research directions."
        ),
        "job": "Stay oriented",
        "jobs_summary": (
            "Parks ideas in `todo/`, triages `todo/TODO_REGISTRY.md`, and brainstorms research directions."
        ),
        "ref_one_line": "Park ideas in `todo/`, triage open ideas, or brainstorm directions",
        "ref_writes": "`todo/`, `analysis/ideas/`",
    },
    {
        "name": "harden",
        "primary_verb": "orient",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": "(`reflect`)",
        "common_prompt": ("Reflect on a stretch or ship a learning's check as a test", "`/lucid-lab:harden`"),
        "commands_summary": (
            "Reflects on a stretch to propose `.living/learnings.md` entries and ships structural mitigations as tests."
        ),
        "job": "Learn",
        "jobs_summary": (
            "Reflects on a work stretch to propose `.living/learnings.md` entries "
            "and ships structural mitigations as tests."
        ),
        "ref_one_line": "Reflect on a stretch and ship a learning's check as a test",
        "ref_writes": "a test file and `.living/learnings.md`",
    },
    {
        "name": "transfer",
        "primary_verb": "orient",
        "group": "Orientation, reporting, ideas & learning",
        "modes_note": None,
        "common_prompt": ("Cross-pollinate `.living/learnings.md` across sibling projects", "`/lucid-lab:transfer`"),
        "commands_summary": (
            "Cross-pollinates `.living/learnings.md` across sibling projects in a meta-project, "
            "writing only after confirmation."
        ),
        "job": "Learn",
        "jobs_summary": (
            "Proposes `.living/learnings.md` transfers across related subprojects, "
            "and writes them after you confirm."
        ),
        "ref_one_line": "Cross-pollinate `.living/learnings.md` across related projects",
        "ref_writes": "target `.living/learnings.md`, transfer report",
    },
]

# Single source for `docs/commands.md` ("Typed commands") and `docs/reference/compatibility.md` ("(a) Typed commands").
TYPED_COMMANDS = (
    ("`approve`", "Approve the plan card shown last."),
    ("`approve plan <hash>`", "Approve an older waiting plan card by hash."),
    ("`approve amendment <hash>`", "Approve an amendment card."),
    ("`approve freeze <hash>`", "Approve a freeze card: the pins become the scripts you reviewed."),
    ("`approve resume <hash>`", "Re-bind this session to an existing approved plan by hash."),
    ("`approve <number>`", "Answer the comprehension question when `checkpoint_steps` is set."),
    ("`card <hash>`", "Show the full card. Add `checks` or `diff` for one part."),
    ("`freeze <hash>`", "Show the freeze card: scripts changed since approval, with diffs."),
    (
        "`mode explore`",
        "Enter session-scoped ungated `explore` mode (no approval cards, no `LUCID_LAB_EXPLORE=1` prefix; "
        "auto-returns to `mindful` on new sessions).",
    ),
    (
        "`mode explore <hash>`",
        "Enter session-scoped `explore` detour bounded to an active approved plan's analysis paths.",
    ),
    (
        "`mode explore --repo`",
        "Enter repo-wide ungated `explore` mode while keeping `where`, `focus`, and `mode status` active.",
    ),
    (
        "`mode explore --unsafe`",
        "Enter session-scoped `explore` mode without the 2-rule catastrophic fuse "
        "(keeps `.lucid-lab/` approval-forgery wall).",
    ),
    (
        "`mode mindful`",
        "Return to gated `mindful` harness mode and run the Re-Entry Airlock check.",
    ),
    (
        "`mode status`",
        "Show the deterministic active mode, scope, safety floor, harness summary, and host-enforced capabilities.",
    ),
    (
        "`mode preview`",
        "Show the deterministic Mindful flight-plan preview "
        "(autonomy, write scope, spawn caps, breakpoints, model routing).",
    ),
    (
        "`mode harness <default\\|supervised\\|airlock\\|enforce\\|shadow>`",
        "Inspect (`mode harness` / `mode harness status`) or switch Mindful Flight Controller autonomy "
        "and/or enforcement in `.lucid-lab/harness.json` without editing JSON "
        "(also accepts `<level> <enforce\\|shadow>`).",
    ),
    ("`allow explore`, `explore on`", "Allow exploratory runs (prefixed `LUCID_LAB_EXPLORE=1`) for this session."),
    ("`allow explore <hash>`, `explore on <hash>`", "The same, limited to that plan's analysis paths."),
    ("`stop explore`, `explore off`", "End the explore permission."),
    (
        "`gate off`, `gate on`",
        "Switch the whole gate off or on. While off, nothing is checked or recorded (the task tracker keeps running).",
    ),
    ("`/goal <condition>`", "Claude Code command. The gate pauses itself until the goal ends."),
    ("`send packet <12-64 hex>`", "Consent to send one prepared review packet."),
    ("`confirm write <8 hex>`", "Consent to one pending write, when `confirm_writes` is on."),
    ("`hints on`, `hints off`", "Turn one-line command suggestions on or off."),
    ("`focus <folder>`", "Say which analysis this session works on. Also `focus status` and `focus end`."),
    (
        "`where`, `where short`, `where all`",
        "A short card for the focused analysis: aim, where it stands, what to do next. "
        "Answered by the gate (stays active in `mode explore`; when `gate off` or paused by Claude `/goal`, "
        "use `/lucid-lab:where`); nothing is run.",
    ),
)

# Condensed job-grouped summary of typed commands for `docs/concepts/jobs.md`.
JOBS_TYPED_COMMANDS = (
    ("`approve`, `approve plan`, `approve amendment`, `approve resume`", "Decide", "The decision itself, typed by you."),
    ("`card <hash>` (`checks`, `diff`, `full`)", "Decide", "Shows the evidence behind the card."),
    ("`freeze`, `approve freeze`", "Check", "The diff since approval, reviewed once before a reportable run."),
    (
        "`mode explore`, `mode mindful`",
        "Decide",
        "Switch between ungated `explore` (with 2-rule safety fuse) and gated `mindful` (Re-Entry Airlock).",
    ),
    (
        "`mode status`, `mode preview`, `mode harness`",
        "Stay oriented",
        "Inspect active mode/capabilities and switch Mindful autonomy/enforcement without editing JSON.",
    ),
    ("`allow explore`, `stop explore`", "Decide", "Legacy env-prefixed exploration permission."),
    ("`send packet`", "Decide", "Consent to send one review packet."),
    ("`approve <number>`", "Decide", "Answers the comprehension question when `checkpoint_steps` is set in `gate.json`; off by default."),
    ("`focus`, `where`", "Stay oriented", "Name the analysis; show its card."),
    ("`hints on`, `hints off`", "Stay oriented", "One-line suggestions of the next command."),
    ("`confirm write`", "control-only", "Consent record for one write; opt-in."),
    ("`gate off`, `gate on`, `/goal`", "control-only", "Switch the mechanism."),
)

EXTRA_COMMON_PROMPTS = (
    (
        "Switch to ungated explore or adjust Mindful autonomy without editing JSON",
        "type `mode explore`, `mode mindful`, or `mode harness <default\\|supervised\\|airlock\\|enforce\\|shadow>`",
    ),
)


def read_live_skills(repo: str) -> dict[str, dict[str, object]]:
    """Read `name`, `user` (disable-model-invocation), and `description` from every skills/*/SKILL.md."""
    found: dict[str, dict[str, object]] = {}
    for path in sorted(glob.glob(os.path.join(repo, "skills", "*", "SKILL.md"))):
        folder = os.path.basename(os.path.dirname(path))
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        parts = text.split("---", 2)
        fm = parts[1] if text.startswith("---") and len(parts) == 3 else ""
        name_m = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
        fm_name = name_m.group(1).strip() if name_m else folder
        user = re.search(r"^disable-model-invocation:\s*true\s*$", fm, re.M) is not None
        desc_m = re.search(r"^description:\s*(.*)$", fm, re.M)
        desc = desc_m.group(1).strip() if desc_m else ""
        if len(desc) >= 2 and desc[0] == desc[-1] and desc[0] in "\"'":
            desc = desc[1:-1].replace('\\"', '"')
        found[folder] = {
            "folder": folder,
            "name": fm_name,
            "user": user,
            "description": desc,
        }
    return found


def validate_registry(repo: str, live: dict[str, dict[str, object]]) -> list[str]:
    """Validate 1-to-1 registry parity with skills/*/SKILL.md and prompt regexes."""
    problems: list[str] = []
    reg_names = [s["name"] for s in SKILLS]
    dups = sorted({n for n in reg_names if reg_names.count(n) > 1})
    if dups:
        problems.append("sync_doc_tables: duplicate SKILLS entries: {}".format(dups))
    reg_set = set(reg_names)
    live_set = set(live.keys())
    if live_set - reg_set:
        problems.append("sync_doc_tables: skills on disk missing from SKILLS registry: {}".format(sorted(live_set - reg_set)))
    if reg_set - live_set:
        problems.append("sync_doc_tables: SKILLS registry entries missing on disk: {}".format(sorted(reg_set - live_set)))
    for folder, info in sorted(live.items()):
        if info["name"] != folder:
            problems.append("sync_doc_tables: skills/{}/SKILL.md frontmatter name={!r} != folder".format(folder, info["name"]))
        if not info["description"]:
            problems.append("sync_doc_tables: skills/{}/SKILL.md has empty description".format(folder))
    valid_groups = set(SKILL_GROUPS)
    valid_verbs = {v[0] for v in PRIMARY_VERB_DEFS}
    for entry in SKILLS:
        if entry["group"] not in valid_groups:
            problems.append("sync_doc_tables: skill {!r} has unknown group {!r}".format(entry["name"], entry["group"]))
        if entry["primary_verb"] not in valid_verbs:
            problems.append("sync_doc_tables: skill {!r} has unknown primary_verb {!r}".format(entry["name"], entry["primary_verb"]))

    # Cross-check typed commands against PROMPT_FILES regexes.
    pattern_lines: list[str] = []
    mode_text = ""
    for rel in PROMPT_FILES:
        full = os.path.join(repo, rel)
        if not os.path.isfile(full):
            continue
        with open(full, encoding="utf-8") as handle:
            content = handle.read()
        if rel == "hooks/mode.py":
            mode_text = content
        pattern_lines.extend(line for line in content.splitlines() if "re.compile" in line)
    pattern_text = "\n".join(pattern_lines)
    mode_cmd_match = re.search(r"MODE_CMD\s*=\s*re\.compile\(r\"[^\"]*mode\\s\+\(([^)]+)\)", mode_text)
    mode_subverbs = set(mode_cmd_match.group(1).split("|")) if mode_cmd_match else set()

    for cmd_cell, _ in TYPED_COMMANDS:
        spans = re.findall(r"`([^`]+)`", cmd_cell)
        if not spans:
            problems.append("sync_doc_tables: typed command cell has no code span: {!r}".format(cmd_cell))
            continue
        tokens = spans[0].split()
        word = tokens[0]
        if not re.search(r"re\.compile\(.*(?<![\w-])" + re.escape(word) + r"(?![\w-])", pattern_text):
            problems.append("sync_doc_tables: no prompt regex for typed command `{}`".format(word))
        if word == "mode" and len(tokens) >= 2 and mode_subverbs:
            sub = tokens[1]
            if sub not in mode_subverbs:
                problems.append("sync_doc_tables: `mode {}` not in hooks/mode.py MODE_CMD ({})".format(sub, sorted(mode_subverbs)))
    return problems


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def render_blocks(repo: str, live: dict[str, dict[str, object]]) -> dict[str, dict[str, str]]:
    """Render every managed block for all 6 documentation files."""
    active = [s for s in SKILLS if s["name"] in live]
    total = len(active)
    primary_names = {v[2] for v in PRIMARY_VERB_DEFS}
    other_count = total - len(primary_names & set(live))

    # 1. README.md
    readme_verb_summary = (
        "Start with four entry verbs; the remaining {} skills stay available as specialist commands "
        "and aliases (`where --skills` lists all {})."
    ).format(other_count, total)
    readme_all_skills_bullet = (
        "- **[All {} skills](docs/concepts/jobs.md)**, **[Commands](docs/commands.md)** & "
        "**[Package development](docs/guides/develop-a-package.md)** — full skill map, typed commands, "
        "and iterative tool development."
    ).format(total)

    # 2. docs/commands.md & 5. docs/reference/compatibility.md (shared typed commands table)
    typed_table = _md_table(["You type", "Meaning"], [[c, m] for c, m in TYPED_COMMANDS])

    commands_skill_rows = []
    for entry in active:
        name = entry["name"]
        label = "`{}` (you)".format(name) if live[name]["user"] else "`{}`".format(name)
        commands_skill_rows.append([label, entry["commands_summary"]])
    commands_skills_table = _md_table(["Skill", "What it does"], commands_skill_rows)

    # 3. docs/skills.md
    skills_intro = (
        "Lucid Lab ships {} unified skills covering planning, gating, execution, verification, "
        "scientific review, and project memory. New here? The [jobs page](concepts/jobs.md) maps each skill "
        "to the job it serves, and [Usage tiers](usage.md) shows the order to adopt them."
    ).format(total)
    skills_primary_lead = (
        "Most work starts from four entry verbs. All {} skills remain available as aliases and specialists below."
    ).format(total)

    common_rows: list[list[str]] = []
    for entry in active:
        if entry["common_prompt"] is not None:
            need, cmd = entry["common_prompt"]
            common_rows.append([need, cmd])
    for need, cmd in EXTRA_COMMON_PROMPTS:
        common_rows.append([need, cmd])
    skills_common_prompts = _md_table(["Need", "Command"], common_rows)

    grouped_lines = ["## All {} skills".format(total), ""]
    for group in SKILL_GROUPS:
        items = []
        for entry in active:
            if entry["group"] != group:
                continue
            name = entry["name"]
            link = "[{0}](reference/skills/{0}.md)".format(name)
            if entry["modes_note"]:
                link += " " + entry["modes_note"]
            items.append(link)
        if items:
            grouped_lines.append("- **{}:** {}.".format(group, ", ".join(items)))
    skills_grouped = "\n".join(grouped_lines)

    # 4. docs/concepts/jobs.md
    primary_rows = []
    for key, verb, primary_skill, cmd, role in PRIMARY_VERB_DEFS:
        specialists = [
            "`{}`".format(entry["name"])
            for entry in active
            if entry["primary_verb"] == key and entry["name"] != primary_skill
        ]
        primary_rows.append([verb, cmd, role, ", ".join(specialists)])
    jobs_primary_verbs = "\n".join([
        (
            "Daily work starts from four primary entry verbs; the other {} skills remain available "
            "as aliases and specialists when needed (`where --skills` lists all {}):"
        ).format(other_count, total),
        "",
        _md_table(["Verb", "Command", "Role", "Specialist skills"], primary_rows),
    ])

    jobs_skills_rows = [
        ["`{}`".format(entry["name"]), entry["job"], entry["jobs_summary"]]
        for entry in active
    ]
    jobs_skills = "\n".join([
        (
            "All {} skills, one row each. \"control-only\" means the skill is part of the mechanism "
            "and serves no job by itself."
        ).format(total),
        "",
        _md_table(["Skill", "Job", "What it shows or does"], jobs_skills_rows),
    ])

    jobs_typed_commands = _md_table(
        ["Command", "Job", "Note"],
        [[c, j, n] for c, j, n in JOBS_TYPED_COMMANDS],
    )

    # 5. docs/reference/compatibility.md
    compat_skills = "\n".join([
        (
            "1.x status: not decided (TODO-UD-62-SURFACES). Source: the folders under `skills/`. "
            "There are {}."
        ).format(total),
        "",
        _md_table(["Skill"], [["`{}`".format(name)] for name in sorted(live.keys())]),
    ])

    # 6. docs/reference/index.md
    ref_rows = []
    toctree_entries = []
    for entry in active:
        name = entry["name"]
        page = os.path.join(repo, "docs", "reference", "skills", "{}.md".format(name))
        if os.path.isfile(page):
            link = "[{0}](skills/{0}.md)".format(name)
            toctree_entries.append("skills/{}".format(name))
        else:
            link = "[{0}](../../skills/{0}/SKILL.md)".format(name)
        ref_rows.append([link, entry["ref_one_line"], entry["ref_writes"]])
    reference_index_skills = _md_table(["Skill", "One line", "Writes"], ref_rows)
    reference_index_toctree = "\n".join([
        "```{toctree}",
        ":hidden:",
        ":caption: Skills",
        ":maxdepth: 1",
        "",
        *toctree_entries,
        "```",
    ])

    return {
        "README.md": {
            "readme_verb_summary": readme_verb_summary,
            "readme_all_skills_bullet": readme_all_skills_bullet,
        },
        "docs/commands.md": {
            "commands_typed": typed_table,
            "commands_skills": commands_skills_table,
        },
        "docs/skills.md": {
            "skills_intro": skills_intro,
            "skills_primary_lead": skills_primary_lead,
            "skills_common_prompts": skills_common_prompts,
            "skills_grouped": skills_grouped,
        },
        "docs/concepts/jobs.md": {
            "jobs_primary_verbs": jobs_primary_verbs,
            "jobs_skills": jobs_skills,
            "jobs_typed_commands": jobs_typed_commands,
        },
        "docs/reference/compatibility.md": {
            "compat_typed_commands": typed_table,
            "compat_skills": compat_skills,
        },
        "docs/reference/index.md": {
            "reference_index_skills": reference_index_skills,
            "reference_index_toctree": reference_index_toctree,
        },
    }


def _block_pattern(block_id: str) -> re.Pattern[str]:
    return re.compile(
        r"(<!-- BEGIN:gen:" + re.escape(block_id) + r" -->\n)(.*?)(\n<!-- END:gen:" + re.escape(block_id) + r" -->)",
        re.DOTALL,
    )


def apply_blocks(rel: str, text: str, blocks: dict[str, str]) -> tuple[str, list[str]]:
    """Replace every expected marker-fenced block in `text`. Returns (new_text, problems)."""
    problems: list[str] = []
    updated = text
    for block_id, expected in blocks.items():
        pat = _block_pattern(block_id)
        matches = list(pat.finditer(updated))
        if not matches:
            problems.append("{}: missing marker block `<!-- BEGIN:gen:{} --> ... <!-- END:gen:{} -->`".format(
                rel, block_id, block_id))
            continue
        if len(matches) > 1:
            problems.append("{}: duplicate marker block `{}` ({} occurrences)".format(rel, block_id, len(matches)))
            continue
        updated = pat.sub(lambda m, body=expected: m.group(1) + body + m.group(3), updated, count=1)
    return updated, problems


def check_all(repo: str = REPO, overrides: dict[str, str] | None = None) -> list[str]:
    """Verify registry parity, prompt regexes, and all generated blocks. Return list of problems."""
    live = read_live_skills(repo)
    problems = validate_registry(repo, live)
    if problems:
        return problems
    rendered = render_blocks(repo, live)
    overrides = overrides or {}
    for rel, blocks in rendered.items():
        if rel in overrides:
            current = overrides[rel]
        else:
            full = os.path.join(repo, rel)
            if not os.path.isfile(full):
                problems.append("{}: target file missing".format(rel))
                continue
            with open(full, encoding="utf-8") as handle:
                current = handle.read()
        updated, block_problems = apply_blocks(rel, current, blocks)
        problems.extend(block_problems)
        if not block_problems and updated != current:
            drifted = []
            for block_id, expected in blocks.items():
                m = _block_pattern(block_id).search(current)
                if m and m.group(2) != expected:
                    drifted.append(block_id)
            problems.append(
                "{}: out of sync in block(s) {} — run `./hooks/llpy tests/sync_doc_tables.py --write`".format(
                    rel, ", ".join(drifted) or "(unknown)"
                )
            )
    return problems


def write_all(repo: str = REPO) -> tuple[list[str], list[str]]:
    """Regenerate all marker-fenced blocks across the 6 files. Return (changed_files, problems)."""
    live = read_live_skills(repo)
    problems = validate_registry(repo, live)
    if problems:
        return [], problems
    rendered = render_blocks(repo, live)
    changed: list[str] = []
    for rel, blocks in rendered.items():
        full = os.path.join(repo, rel)
        if not os.path.isfile(full):
            problems.append("{}: target file missing".format(rel))
            continue
        with open(full, encoding="utf-8") as handle:
            current = handle.read()
        updated, block_problems = apply_blocks(rel, current, blocks)
        if block_problems:
            problems.extend(block_problems)
            continue
        if updated != current:
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(updated)
            changed.append(rel)
    return changed, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or verify marker-fenced skill & command doc tables.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Exit 0 if all generated doc blocks are in sync, else 1.")
    mode.add_argument("--write", action="store_true", help="Update all generated doc blocks in place.")
    parser.add_argument("--repo", default=REPO, help="Repository root (default: repo containing this script).")
    args = parser.parse_args(argv)

    if args.check:
        problems = check_all(args.repo)
        if problems:
            for item in problems:
                print("sync_doc_tables: " + item, file=sys.stderr)
            return 1
        live = read_live_skills(args.repo)
        rendered = render_blocks(args.repo, live)
        n_blocks = sum(len(b) for b in rendered.values())
        print("OK: {} generated blocks across {} files in sync ({} skills).".format(
            n_blocks, len(rendered), len(live)))
        return 0

    changed, problems = write_all(args.repo)
    if problems:
        for item in problems:
            print("sync_doc_tables: " + item, file=sys.stderr)
        return 1
    if changed:
        print("Updated {} file(s): {}".format(len(changed), ", ".join(changed)))
    else:
        print("All files already up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
