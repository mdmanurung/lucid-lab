# Skill reference

Lucid Lab ships 23 unified skills covering planning, gating, execution, verification, scientific review, and project memory. New here? The [jobs page](concepts/jobs.md) maps each skill to the job it serves, and [Usage tiers](usage.md) shows the order to adopt them.

Commands use `/lucid-lab:<skill>` in Claude Code, OpenCode, and Antigravity, or `$lucid-lab:<skill>` in Codex. Script-backed subcommands also run directly via `hooks/ll <command>`. See [Host compatibility](installation.md#host-compatibility).

![Planning, execution, inspection, continuity and retained lessons are different tasks. The skill reference below gives their actual read/write behavior and prerequisites.](figures/task-skills.svg)

## Four primary entry verbs

Most work starts from four entry verbs. All 23 skills remain available as aliases and specialists below.

| Need | Primary verb |
|---|---|
| Plan, scope, or source consequential choices (gate on or off) | `/lucid-lab:grill <your question>` |
| Run an analysis using registered datasets, conventions, and `scilintr` | `/lucid-lab:analyze <name>` |
| Check a completed run, audit a manuscript, or save provenance | `/lucid-lab:verify <hash>` |
| See where an analysis stands, switch focus, list skills, or re-pitch | `where` (or `/lucid-lab:where`) |

## Specialist and alias prompts

| Need | Command |
|---|---|
| Enable the gate (`--preset`), set up a repo, build a wizard, or migrate | `/lucid-lab:init` |
| Initialize `.living/` project memory or install convention packs | `/lucid-lab:core living-init` |
| Audit analytical code, statistics, and results before freezing | `/lucid-lab:review` |
| Create an analysis folder | `/lucid-lab:new-analysis analysis/<name>: <question>` |
| Import raw datasets with metadata and sample-ledger checks | `/lucid-lab:ingest <dataset>` |
| Fill Quarto report or generate PDF/HTML report | `/lucid-lab:report <folder>` |
| Resume in a fresh session (or arm cross-session handoff) | `/lucid-lab:handoff` |
| Say which analysis this session works on | type `focus <folder>` or `/lucid-lab:where` |
| See what changed against the approved plan | `/lucid-lab:track-changes` |
| Write checks before code, toy prototype, or plot-first evidence | `/lucid-lab:check-first` |
| Find why a result looks wrong, diff tables, or inspect structure | `/lucid-lab:diagnose-result` |
| Resolve past decisions, manage `GLOSSARY.md`, or write a research note | `/lucid-lab:decision-status` |
| Run experiment trees, package check loops, or engine searches | `/lucid-lab:iterate` |
| Reflect on a stretch or ship a learning's check as a test | `/lucid-lab:harden` |
| Park an idea, triage `todo/TODO_REGISTRY.md`, or brainstorm | `/lucid-lab:ideas <idea>` |
| Cross-pollinate `.living/learnings.md` across sibling projects | `/lucid-lab:transfer` |
| Run an independent pre-approval plan review | `/lucid-lab:plan-review` |
| Check data-contract assumptions against a table or H5AD | `/lucid-lab:data-contract-check` |
| Address `@codex` PR review comments across a branch | `/lucid-lab:codex-review` |
| Run an approved plan hash as a bounded `/goal` contract (Antigravity) | `/lucid-lab:goal-run <hash>` |

To learn how the gate works, read [the approval gate](approval-gate.md) and the [verification reference](verification.md).

## All 23 skills

- **Planning & scoping:** [grill](reference/skills/grill.md) (`visual`, `map`, `questionnaire`, `promote explore`), [plan-review](reference/skills/plan-review.md), [data-contract-check](reference/skills/data-contract-check.md), [decision-status](reference/skills/decision-status.md) (`glossary`, `research-note`).
- **Setup, data & project memory:** [init](reference/skills/init.md) (`gate`, `--preset`, `repo`, `wizard`, `migrate`), [core](reference/skills/core.md) (`living-init`, `install-convention`, `crystallize`, `crystallize-findings`, `recall`, `contribute`, `knowledge-init`), [new-analysis](reference/skills/new-analysis.md), [ingest](reference/skills/ingest.md).
- **Execution, checking & iteration:** [analyze](reference/skills/analyze.md), [goal-run](reference/skills/goal-run.md) (bounded `/goal` contract on Antigravity), [check-first](reference/skills/check-first.md) (`prototype`), [diagnose-result](reference/skills/diagnose-result.md) (`structure`), [iterate](reference/skills/iterate.md) (`package`, `engine`).
- **Scientific review & provenance:** [review](reference/skills/review.md) (`grill`, tripwires), [codex-review](reference/skills/codex-review.md), [verify](reference/skills/verify.md) (`report`, `write`, `manuscript`, `stale`, `status`, `diff`, `explore`, `multiplicity`, `runs`, `refs`, `disclose`, `crate`, `reproduce`, `knobs`), [track-changes](reference/skills/track-changes.md).
- **Orientation, reporting, ideas & learning:** [where](reference/skills/where.md) (`focus`, `--skills`, `re-pitch`), [handoff](reference/skills/handoff.md) (`resume`, `test`, `bg`), [report](reference/skills/report.md) (`artifact`, claim ledger), [ideas](reference/skills/ideas.md) (`triage`, `brainstorm`), [harden](reference/skills/harden.md) (`reflect`), [transfer](reference/skills/transfer.md).
