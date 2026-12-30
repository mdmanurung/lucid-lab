# Reference

One page per skill, then the pages about the gate, its settings and its files. Each entry states what the code does at this version. For how to do a task, use the guides. For why Lucid Lab is built this way, use the concepts pages.

## Skills

Every skill is a slash command in Claude Code, OpenCode and Antigravity (`/lucid-lab:<name>`), and a `$` command in Codex (`$lucid-lab:<name>`). Helper scripts run through `hooks/ll` or `hooks/llpy` (a Python 3.12+ entrypoint without a `.sh` suffix, so `.living/` post-action script detectors ignore it).

| Skill | One line | Writes |
|---|---|---|
| [init](skills/init.md) | Turn the approval gate on, set up a repo, or build a setup wizard | `.lucid-lab/gate.json`, `.gitignore`, `setup/<topic>.sh` |
| [grill](skills/grill.md) | Turn a task into a sourced plan, visual deck, map, or questionnaire and wait for approval | `.lucid-lab-artifacts/`, `MAP.md` |
| [data-contract-check](skills/data-contract-check.md) | Test a plan's data assumptions against the sample table | nothing by default |
| [decision-status](skills/decision-status.md) | Work out which past decision binds, manage `GLOSSARY.md`, or write a cited note | `.living/decisions.md`, `GLOSSARY.md` |
| [verify](skills/verify.md) | Check what ran against the approved plan, audit manuscripts, and record provenance | `provenance/` on `write` |
| [track-changes](skills/track-changes.md) | Show what changed in one analysis since its approved plan | `.lucid-lab/track-changes/`, `<analysis>/journal/checkpoints/` |
| [plan-review](skills/plan-review.md) | Independent review of a plan before you approve it | `.lucid-lab/review-packets/` |
| [new-analysis](skills/new-analysis.md) | Scaffold an analysis folder | the new folder |
| [report](skills/report.md) | Fill the scaffolded Quarto report or build a PDF/HTML report | `reports/<name>.qmd`, one `## Outputs` row |
| [ideas](skills/ideas.md) | Park ideas in `todo/`, triage open ideas, or brainstorm directions | `todo/`, `analysis/ideas/` |
| [handoff](skills/handoff.md) | Write `HANDOFF.md` and arm the next session to resume | `HANDOFF.md`, `.lucid-lab/resume.json` |
| [harden](skills/harden.md) | Reflect on a stretch and ship a learning's check as a test | a test file and `.living/learnings.md` |
| [iterate](skills/iterate.md) | Run a tree of experiments, package check loop, or engine search | `plans/tree.jsonl`, `exp/<slug>` git branches |
| [explore](skills/explore.md) | Route ungated `mode explore` goals to empirical pilot tests, prototypes, hillclimbing, or blinded arenas | `_explore/`, `exp/<slug>`, `logs/decisions.tsv` |
| [where](skills/where.md) | Show an analysis orientation card, focus folder, skills router, or re-pitch | `.lucid-lab/now/`, `.lucid-lab/focus/` |
| [check-first](skills/check-first.md) | Write known-answer checks before code, prototype on toys, enforce plot-first evidence | a check file or prototype |
| [diagnose-result](skills/diagnose-result.md) | Find why a result looks wrong, diff tables, or audit folder structure | tagged debug files in a scratch folder, removed after |
| [core](skills/core.md) | Initialize and maintain `.living/` decisions, learnings, findings, and conventions | `.living/`, `MYCELIUM.md`, manifests |
| [analyze](skills/analyze.md) | Run analyses using registered datasets, conventions, and validation checks | analysis outputs, `.living/` logs |
| [review](skills/review.md) | Audit analytical code, statistics, bioinformatics, and stated results | `.living/outputs/reviews/` |
| [ingest](skills/ingest.md) | Import raw datasets with provenance, validation, and manifest updates | `data/raw/`, `data/metadata/`, `DATA_MANIFEST.md` |
| [transfer](skills/transfer.md) | Cross-pollinate `.living/learnings.md` across related projects | target `.living/learnings.md`, transfer report |
| [codex-review](skills/codex-review.md) | Fix Codex PR review findings with a branch-wide error-pattern sweep | code fixes, branch tests, PR reply |
| [goal-run](skills/goal-run.md) | Run an approved plan hash as a bounded `/goal` contract on Antigravity | `.lucid-lab/goal/<session>.json` |

## Gate and files

| Page | What it covers |
|---|---|
| [Gate](gate.md) | hook events on each host, typed commands, every allow, deny and notice, what the gate does not trace |
| [Approval gate (full)](approval-gate-full.md) | card fields, pinned inputs, receipt fields, `.living/` post-action protocol, and limits |
| [gate.json](gate-json.md) | all 25 settings with default, type and validation |
| [Verification (full)](verification-full.md) | status rules, lineage joins, output producers, citations, disclosure draft, and exit codes |
| [State files](state-files.md) | every file under `.lucid-lab/` and `provenance/`, who writes and reads it, and the 1.x compatibility surface |
| [Task tracker](task-tracker.md) | how requests, evidence logs, and `labbook/` entries are recorded on Claude Code and Antigravity |
| [Schema registry](schemas.md) | every `lucid-lab.<name>.v<N>` schema name, who writes and reads it, and the two marker conventions |
| [Platform](platform.md) | the Python floor, CI images, Node version and tested Mycelium versions, each quoted from its file |
| [Compatibility](compatibility.md) | the policy for 1.x and a declared table per surface, each pinned to its code |

## Reading the "confirmation" lines

Many skills ask you before they write. On each page, a step is labelled one of two ways:

- **Enforced by the gate or the script.** A hook or script does it regardless of what the agent decides. Examples: only your typed `approve plan <hash>` creates an approval; `init` never overwrites an existing `gate.json`; `review_packet.py verify` refuses when its consent record does not match.
- **The agent's instruction.** The skill tells the agent to ask first, but nothing stops it from running the command. Examples: asking before `verify write`, before appending to `.living/decisions.md`, before editing a learning. Check what the agent did; do not rely on the prompt.

See [How control works](../concepts/control-model.md), [Gaps and passes](../concepts/gaps-and-passes.md) and [What the tool does not guarantee](../concepts/not-guaranteed.md).

## Guides by task

[Plan an analysis](../guides/plan-an-analysis.md) · [Approve and run](../guides/approve-and-run.md) · [Verify and record provenance](../guides/verify-and-provenance.md) · [Amend, freeze, re-scope](../guides/amend-freeze-rescope.md) · [Stay oriented](../guides/stay-oriented.md) · [Hand off](../guides/hand-off.md) · [Second-model review](../guides/second-model-review.md) · [Harden against repeats](../guides/harden-against-repeats.md) · [Living repositories and plain repos](../guides/with-mycelium-or-plain-repo.md) · [Develop a package](../guides/develop-a-package.md)

```{toctree}
:hidden:
:caption: Skills
:maxdepth: 1

skills/init
skills/grill
skills/data-contract-check
skills/decision-status
skills/verify
skills/track-changes
skills/plan-review
skills/new-analysis
skills/report
skills/ideas
skills/handoff
skills/harden
skills/iterate
skills/explore
skills/where
skills/check-first
skills/diagnose-result
skills/core
skills/analyze
skills/review
skills/ingest
skills/transfer
skills/codex-review
skills/goal-run
```

```{toctree}
:hidden:
:caption: Gate and Files
:maxdepth: 1

gate
approval-gate-full
gate-json
verification-full
state-files
task-tracker
schemas
platform
compatibility
```
