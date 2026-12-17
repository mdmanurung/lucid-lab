# Skill reference

New here? The [jobs page](concepts/jobs.md) maps each of the 16 Lucid Lab skills to the job it serves. Start with [Usage tiers](usage.md) to choose a workflow. Each skill has a reference page with its synopsis, subcommands, what it writes, its defaults and how to switch it off.

Commands use `/lucid-lab:<skill>` in Claude Code, OpenCode, and Antigravity, or `$lucid-lab:<skill>` in Codex. Script-backed subcommands also run directly via `hooks/ll <command>`. See [Host compatibility](installation.md#host-compatibility).

![Planning, execution, inspection, continuity and retained lessons are different tasks. The skill reference below gives their actual read/write behavior and prerequisites.](figures/task-skills.svg)

## Common prompts

| Need | Command |
|---|---|
| Make a plan, visual deck, analysis map, or questionnaire | `/lucid-lab:grill <your question>` |
| Enable the gate (`--preset`), set up a repo, build a wizard, or migrate | `/lucid-lab:init` |
| Check a completed run, audit a manuscript, or save provenance | `/lucid-lab:verify <hash>` |
| Create an analysis folder | `/lucid-lab:new-analysis analysis/<name>: <question>` |
| Fill Quarto report or generate Mycelium PDF/HTML report | `/lucid-lab:report <folder>` |
| Resume in a fresh session (or arm cross-session handoff) | `/lucid-lab:handoff` |
| Say which analysis this session works on | type `focus <folder>` or `/lucid-lab:where` |
| Remind me where an analysis stands, list skills, or re-pitch | type `where` (or `/lucid-lab:where`) |
| See what changed against the approved plan | `/lucid-lab:track-changes` |
| Write checks before code, toy prototype, or plot-first evidence | `/lucid-lab:check-first` |
| Find why a result looks wrong, diff tables, or inspect structure | `/lucid-lab:diagnose-result` |
| Resolve past decisions, manage `GLOSSARY.md`, or write a research note | `/lucid-lab:decision-status` |
| Run experiment trees, package check loops, or engine searches | `/lucid-lab:iterate` |
| Reflect on a stretch or ship a learning's check as a test | `/lucid-lab:harden` |
| Park an idea, triage `todo/TODO_REGISTRY.md`, or brainstorm | `/lucid-lab:ideas <idea>` |
| Run an independent pre-approval plan review | `/lucid-lab:plan-review` |
| Check data-contract assumptions against a table or H5AD | `/lucid-lab:data-contract-check` |

To learn how the gate works, read [the approval gate](approval-gate.md) and the [verification reference](verification.md).

## `lucid-lab` skills (16)

- **Planning & scoping:** [grill](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/grill.md) (`visual`, `map`, `questionnaire`, `promote explore`), [plan-review](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/plan-review.md), [data-contract-check](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/data-contract-check.md), [decision-status](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/decision-status.md) (`glossary`, `research-note`).
- **Setup & scaffolding:** [init](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/init.md) (`gate`, `--preset`, `repo`, `wizard`, `migrate`), [new-analysis](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/new-analysis.md).
- **Checking, debugging & iteration:** [verify](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/verify.md) (`report`, `write`, `manuscript`, `stale`, `status`, `diff`, `explore`, `multiplicity`, `runs`, `refs`, `disclose`, `crate`, `reproduce`, `knobs`), [track-changes](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/track-changes.md), [check-first](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/check-first.md) (`prototype`, `plot-first`), [diagnose-result](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/diagnose-result.md) (`structure`), [iterate](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/iterate.md) (`package`, `engine`).
- **Orientation, reporting, ideas & hardening:** [where](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/where.md) (`focus`, `--skills`, `re-pitch`), [handoff](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/handoff.md) (`resume`, `test`, `bg`), [report](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/report.md) (`artifact`, Mycelium claim ledger), [ideas](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/ideas.md) (`triage`, `brainstorm`), [harden](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/skills/harden.md) (`reflect`).

## Bundled Mycelium skills (8)

`core`, `analyze`, `review`, `ingest`, `transfer`, `codex-review`, `develop`, and `lifecycle-audit` (see [commands](commands.md#mycelium-skills) and [Mycelium integration](mycelium-integration.md)).
