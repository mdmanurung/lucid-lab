# Provenance and absorbed Mycelium architecture

**Lucid Lab is a single standalone package.** It combines explicit planning, approval gating, execution receipts, and verification with the `.living/` project-memory layer, convention packs, data lineage, and scientific review workflows absorbed from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT).

You can use Lucid Lab in any plain git repository with no `.living/` setup. Run `/lucid-lab:core living-init` only when you want persistent `.living/` memory, convention packs, claim-ledger tracking, and data-lineage hooks.

## How Mycelium was absorbed

In earlier releases, `mycelium-extra` sat alongside a separate `mycelium` plugin. Since `1.0.0-rc.1`, Lucid Lab integrates Mycelium 0.11.0 directly into `skills/`, `network/conventions/`, and `hooks/` under its [MIT notice](https://github.com/mdmanurung/lucid-lab/blob/main/THIRD_PARTY_NOTICES.md):

- **Core memory & workflow skills:** `core` (including `core ingest` and `core transfer` modes), `analyze`, and `review` live directly in `skills/` alongside Lucid Lab's planning, gating, verification, and orientation skills.
- **Merged capabilities:** `harden`, `report`, and `ideas` combine Lucid Lab's gate-aware workflows with `.living/` learnings, claim-ledger PDF/HTML reporting, and `todo/` registry updates.
- **Legacy migration:** `/lucid-lab:init` reads `.mycelium/plugin-root` in older repositories and prints a note when a project still points at an older standalone Mycelium release; run `hooks/ll migrate` to upgrade legacy `mycelium` or `mycelium-extra` repositories in place.

**File interfaces checked against Mycelium 0.9.2 (`2c9d7a4`) on 2026-10-21.**
The data-contract corpus passes, and disposable projects exercise the
todo updater, analysis template, lineage writer, and convention installer. See the
[compatibility and simulation report](https://github.com/mdmanurung/lucid-lab/blob/main/docs/archive/plans/2026-10-21-mycelium-compatibility.md).

These tests use the integrated `skills/core/` and `network/conventions/` copy and fail if it is missing. To run them against another checkout you have inspected:

```bash
MYCELIUM_UPSTREAM=/path/to/mycelium python3.12 tests/test_contract_compatibility.py
MYCELIUM_UPSTREAM=/path/to/mycelium python3.12 tests/test_mycelium_integration.py
```

The installer check also needs the local reviewed pack at
`plans/sc-conventions-revised/network/conventions/single-cell-analysis/`.
Missing upstream or pack inputs produce explicit test skips.

Lucid Lab ships convention packs under `network/conventions/`, including `manuscript-reproducibility`. Packs stay inactive in a repository until you install one:

```bash
python3.12 skills/core/scripts/install_convention.py \
  --name manuscript-reproducibility \
  --network-dir /path/to/lucid-lab/network/conventions \
  --target-dir /path/to/project
```

The installer registers the pack in `.living/conventions/ACTIVE_CONVENTIONS.yaml` and copies its files into `.living/conventions/`.

## Who does what

| Task | Skill or mechanism |
|---|---|
| Set up a new repository | `core living-init` (or `init` in `repo` mode, which adds the gate and `lucid-coder` alignment) |
| Read existing decisions and plan the next analysis | `grill` |
| Create an analysis folder with a plan and tracker | `new-analysis` |
| Approve covered execution and record receipts | The approval gate |
| Implement and execute the analysis | Your normal runner or `analyze` |
| Check the approved plan against the execution record | `verify` |
| Review code and statistics before the final freeze; produce a report | `review` and `report` |
| Maintain decisions, learnings, and findings | `core` and the `.living/` hooks |

## Using an existing living repository

Follow [Usage tiers](usage.md); `grill` reads the project's `.living/` records,
analysis docs, and conventions before planning. Use `new-analysis` only when
you need a new folder. After approval, `/lucid-lab:analyze` continues that folder.
For reportable work, freeze the finished code in a run plan, run it, and verify.

Ask `/lucid-lab:review` to check the methods and code against the approved plan
before the final freeze (see [Two checkpoints](guides/full-workflow.md#two-checkpoints)). After
saving provenance, ask for another review only if `verify` leaves findings
unresolved or a result needs a closer look; it can use
`<analysis>/provenance/plan-<hash>.md` as the plan.

## What the gate and `verify` read from `.living/`

Paths such as `skills/core/...` live directly under the Lucid Lab root. This table documents every file interface between the gate/`verify` subsystem and the `.living/` layer:

| Record | Path | Read by | Used for | When absent |
|---|---|---|---|---|
| Data-lineage manifest | `.living/log/data-lineage/<session>.json`, written at Stop by `skills/core/scripts/extract_data_lineage.py` | `verify` (`lineage_actions`): each action's `ts`, `script`, `bash_cmd`, `bash_exit`, `io_detection`, `outputs`, `lineage_warnings` and session id | A script that lineage saw run in the plan's window, that the gate did not record and the plan does not name, is a gap; an action listing an output is candidate `lineage-record` producer evidence only when joined to one matched attempt | No lineage gaps and no message; unreadable files are skipped |
| Analysis manifest | `analysis/ANALYSIS_MANIFEST.md` (any `*ANALYSIS_MANIFEST.md` tracked by git) | `verify status`: the entry's status word | A `manifest` column | Shown as `not listed` |
| Registered values | `analysis/<name>/outputs/numbers.json`, written by `skills/core/scripts/register_value.py` | `verify`, only when a `<!-- claims -->` line names the file | The claimed number is compared with that cell, read as ordinary JSON | The claim is a gap ("unverified"), not a pass |
| Legacy plugin pointer | `.mycelium/plugin-root` | `init` (version notice, `--diagnose`), `new-analysis`, `ideas` | A one-line note when the version is outside the tested range; template lookup fallback | No note; `new-analysis` uses its bundled template |
| `.living/` folder | `.living/` | `gate`, `new-analysis` | Unignored `.lucid-lab/` warning, post-run protocol reminders, `UPPER_SNAKE_CASE.md` analysis-doc name | Treated as an ordinary repository |
| Todo registry | `todo/TODO_REGISTRY.md` and `todo/<slug>.md`, written via `skills/core/scripts/upsert_table_row.py` | `ideas` (capture writes; triage annotates and sets Status) | A parked idea in the todo table; the next idea to work on | `ideas` creates `todo/` and the registry |
| Decisions and learnings | `.living/decisions.md`, `.living/learnings.md` | `decision-status` (`learnings.md` with `--include-learnings`); `harden` | Which decision still binds; the learning to harden | The skill says so and stops |
| Project memory for planning | `MYCELIUM.md`, `CLAUDE.md`/`AGENTS.md`, `.living/INDEX.md`, manifests, `.living/findings/`, conventions, `.living/outputs/reviews/`, `.living/log/LOG_REGISTRY.md`, `~/.mycelium/knowledge/` | `grill` and `plan-review` (instructions in [`references/mycelium.md`](https://github.com/mdmanurung/lucid-lab/blob/main/skills/grill/references/mycelium.md)) | The plan's sources | Missing manifests, index or findings are treated as normal partial states |

`verify stale` prints a search command for `.living/findings/`; it does not read the findings.

## Evidence limits

- **Lineage is static, and it is not proof of who produced a file.** The lineage extractor detects a run from the command line and finds its inputs and outputs by static scanning (`io_detection: "static"` or `"unresolved"`), then writes the manifest when a session stops. It covers finished sessions only (`bash run.sh`, `./run.sh`, `snakemake`, `sbatch`, `nextflow run`, `python`, `R`, `jupyter`). For `sbatch`, the post-run reminder notes to run the protocol once the job finishes. A lineage record is candidate producer evidence only: it never sets a `supported` producer.
- **A tripwire audit describes tests; it does not run them.** In `skills/core/references/review/deep-tripwires.md`, *audit* plans tests, *scaffold* proposes instrumentation, and only *run* executes checks. An audit document is never accepted as an executed check.
- **A registered number is mutable across runs.** `register_value` upserts: a later run replaces the earlier value silently, so a matching `numbers.json` cell shows the file's current content, not which run wrote it. Use the claims check and `verify` for what ran.

## Routing through `analyze`

`analyze` hands new work to `grill` in a repository with the gate on, so the plan
needs `approve`. With no gate, or after `gate off`, it waits for you to confirm
any open impactful choice before running, unless you say to skip planning. It
does not run `verify`.

## Review brief for `/lucid-lab:review`

`track-changes` writes `.lucid-lab/track-changes/<analysis>/brief.md`: what changed against the approved plan, what is only potential, and what was not observed. Hand that file to `/lucid-lab:review` before a freeze instead of re-deriving the changes. `grill` and `handoff` point to it when it exists. For the evidence behind one item, run `track-changes` with `--explain <item_id>`.

## Boundaries

Planning and data-contract checks are read-only. Scaffolding writes only the new
analysis folder; verification writes only `provenance/` after confirmation.
`decision-status` appends a confirmed resolution; `harden` updates one confirmed
learning after demonstrating its test and appends accepted learnings in `reflect` mode.
`ideas` writes under `todo/` only. Independent plan review advises; only your approval authorizes runs.

The gate keeps its state in `.lucid-lab/`, separate from `.living/`, and `init` ignores it in `.gitignore`. Because the `.living/` Stop hook inspects `git status`, an unignored `.lucid-lab/` folder in a living repository triggers a warning on the approval card: add `.lucid-lab/` to `.gitignore`.

## Credits

Lucid Lab reuses Mycelium's MIT-licensed analysis template and follows its folder,
decision, finding, and memory conventions (Copyright (c) 2024 Mycelium Contributors).
The bundled template retains the
[Mycelium MIT notice](https://github.com/mdmanurung/lucid-lab/blob/main/skills/new-analysis/templates/MYCELIUM_LICENSE).
[scilintr](https://github.com/arjunrajlaboratory/scilintr) supplies scientific
linting; data-contract alerts use ClawBio's expected/observed/evidence format.

Matt Pocock's skills (MIT, Copyright (c) 2026 Matt Pocock) are the source for `tdd`, `diagnosing-bugs`, `improve-codebase-architecture`, `grill-with-docs`, `prototype`, `research`, `wayfinder`, `chief-of-staff`, `wizard`, `wait-what`, `writing-for-agents`, `ask-matt`, `handoff` and `claude-handoff`. The skills `decision-status`, `diagnose-result`, `explore`, `grill`, `handoff`, `harden`, `init` and `where` adapt them.
