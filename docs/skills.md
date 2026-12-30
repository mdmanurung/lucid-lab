# Skill reference

<!-- BEGIN:gen:skills_intro -->
Lucid Lab ships 24 unified skills covering planning, gating, execution, verification, scientific review, and project memory. New here? The [jobs page](concepts/jobs.md) maps each skill to the job it serves, and [Usage tiers](usage.md) shows the order to adopt them.
<!-- END:gen:skills_intro -->

Commands use `/lucid-lab:<skill>` in Claude Code, OpenCode, and Antigravity, or `$lucid-lab:<skill>` in Codex. Script-backed subcommands also run directly via `hooks/ll <command>`. See [Host compatibility](installation.md#host-compatibility).

![Planning, execution, inspection, continuity and retained lessons are different tasks. The skill reference below gives their actual read/write behavior and prerequisites.](figures/task-skills.svg)

## Four primary entry verbs

<!-- BEGIN:gen:skills_primary_lead -->
Most work starts from four entry verbs. All 24 skills remain available as aliases and specialists below.
<!-- END:gen:skills_primary_lead -->

| Need | Primary verb |
|---|---|
| Plan, scope, or source consequential choices (gate on or off) | `/lucid-lab:grill <your question>` |
| Run an analysis using registered datasets, conventions, and `scilintr` | `/lucid-lab:analyze <name>` |
| Check a completed run, audit a manuscript, or save provenance | `/lucid-lab:verify <hash>` |
| See where an analysis stands, switch focus, list skills, or re-pitch | `where` (or `/lucid-lab:where`) |

## Specialist and alias prompts

<!-- BEGIN:gen:skills_common_prompts -->
| Need | Command |
|---|---|
| Run an independent pre-approval plan review | `/lucid-lab:plan-review` |
| Check data-contract assumptions against a table or H5AD | `/lucid-lab:data-contract-check` |
| Resolve past decisions, manage `GLOSSARY.md`, or write a research note | `/lucid-lab:decision-status` |
| Enable the gate (`--preset`, `--harness`), set up a repo, build a wizard, or migrate | `/lucid-lab:init` |
| Initialize `.living/` project memory or install convention packs | `/lucid-lab:core living-init` |
| Create an analysis folder | `/lucid-lab:new-analysis analysis/<name>: <question>` |
| Import raw datasets with metadata and sample-ledger checks | `/lucid-lab:ingest <dataset>` |
| Run ungated pilot experiments, throwaway prototypes, hillclimbing, or blinded arenas (`mode explore`) | `/lucid-lab:explore <goal>` |
| Run an approved plan hash as a bounded `/goal` contract (Antigravity) | `/lucid-lab:goal-run <hash>` |
| Write checks before code, toy prototype, or plot-first evidence | `/lucid-lab:check-first` |
| Find why a result looks wrong, diff tables, or inspect structure | `/lucid-lab:diagnose-result` |
| Run experiment trees, package check loops, or engine searches | `/lucid-lab:iterate` |
| Audit analytical code, statistics, and results before freezing | `/lucid-lab:review` |
| Address `@codex` PR review comments across a branch | `/lucid-lab:codex-review` |
| See what changed against the approved plan | `/lucid-lab:track-changes` |
| Say which analysis this session works on | type `focus <folder>` or `/lucid-lab:where` |
| Resume in a fresh session (or arm cross-session handoff) | `/lucid-lab:handoff` |
| Fill Quarto report or generate PDF/HTML report | `/lucid-lab:report <folder>` |
| Park an idea, triage `todo/TODO_REGISTRY.md`, or brainstorm | `/lucid-lab:ideas <idea>` |
| Reflect on a stretch or ship a learning's check as a test | `/lucid-lab:harden` |
| Cross-pollinate `.living/learnings.md` across sibling projects | `/lucid-lab:transfer` |
| Switch to ungated explore or adjust Mindful autonomy without editing JSON | type `mode explore`, `mode mindful`, or `mode harness <default\|supervised\|airlock\|enforce\|shadow>` |
<!-- END:gen:skills_common_prompts -->

To learn how the gate works, read [the approval gate](approval-gate.md) and the [verification reference](verification.md).

<!-- BEGIN:gen:skills_grouped -->
## All 24 skills

- **Planning & scoping:** [grill](reference/skills/grill.md) (`visual`, `map`, `questionnaire`, `promote explore`), [plan-review](reference/skills/plan-review.md), [data-contract-check](reference/skills/data-contract-check.md), [decision-status](reference/skills/decision-status.md) (`glossary`, `research-note`, `--decisions-tsv`).
- **Setup, data & project memory:** [init](reference/skills/init.md) (`gate`, `--preset`, `--harness`, `repo`, `wizard`, `migrate`), [core](reference/skills/core.md) (`living-init`, `install-convention`, `crystallize`, `crystallize-findings`, `recall`, `contribute`, `knowledge-init`), [new-analysis](reference/skills/new-analysis.md), [ingest](reference/skills/ingest.md).
- **Execution, checking & iteration:** [analyze](reference/skills/analyze.md), [explore](reference/skills/explore.md) (`prototype`, `hillclimb`, `arena`, `figure-it-out`), [goal-run](reference/skills/goal-run.md) (bounded `/goal` contract on Antigravity), [check-first](reference/skills/check-first.md) (`prototype`), [diagnose-result](reference/skills/diagnose-result.md) (`structure`), [iterate](reference/skills/iterate.md) (`package`, `engine`).
- **Scientific review & provenance:** [review](reference/skills/review.md) (`grill`, tripwires), [codex-review](reference/skills/codex-review.md), [verify](reference/skills/verify.md) (`report`, `write`, `close`, `promote`, `manuscript`, `stale`, `status`, `diff`, `explore`, `multiplicity`, `runs`, `refs`, `disclose`, `crate`, `reproduce`, `knobs`), [track-changes](reference/skills/track-changes.md).
- **Orientation, reporting, ideas & learning:** [where](reference/skills/where.md) (`focus`, `--skills`, `re-pitch`), [handoff](reference/skills/handoff.md) (`resume`, `test`, `bg`), [report](reference/skills/report.md) (`artifact`, claim ledger), [ideas](reference/skills/ideas.md) (`triage`, `brainstorm`), [harden](reference/skills/harden.md) (`reflect`), [transfer](reference/skills/transfer.md).
<!-- END:gen:skills_grouped -->
