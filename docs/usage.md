# Usage tiers

**Plan only? Start at Tier 1. Running code? Add Tier 2.** Each tier builds on the one before. They are workflow choices, not settings or pricing. Install the [plugin](installation.md) first. Commands use `/lucid-lab:`; Codex uses `$lucid-lab:`.

| Tier | Use it when | You add |
|---|---|---|
| 1. Plan | You want to clarify a question before writing or running code | `grill` |
| 2. Run with approval | You want execution checked against your plan | `init` once, then `approve` |
| 3. Verify reportable work | Outputs will go into a finding or report | `freeze`, `verify` |
| 4. Full project workflow | You need structure, review and continuity | `new-analysis`, `plan-review`, `handoff`, and more |

![Planning is the first tier. Add approval and receipts for execution, freeze and verification for reportable work, and project continuity tools when needed.](figures/usage-tiers.svg)

Each tier builds on the previous one. These are workflow choices, not settings, prices or measures of research quality.

## Jobs

Five jobs, and the skills that serve each. The [jobs page](concepts/jobs.md) maps all 24 skills.

| Job | Skills | Guide |
|---|---|---|
| Decide | `grill`, `plan-review`, `decision-status` | [Plan an analysis](guides/plan-an-analysis.md) |
| Check | `verify`, `track-changes`, `check-first` | [Verify and record provenance](guides/verify-and-provenance.md) |
| Stay oriented | `where` (with `focus`), `handoff` | [Stay oriented](guides/stay-oriented.md) |
| Leave a record | `report`, `new-analysis`, `handoff` | [Hand off](guides/hand-off.md) |
| Learn | `harden` (with `reflect` mode), `decision-status` (with `glossary` mode) | [Harden against repeats](guides/harden-against-repeats.md) |

The tiers below are the order to adopt the tools in.

## Tier 1: Plan

```text
/lucid-lab:grill Plan a paired treatment-response analysis. Read the sample table and existing decisions first.
```

Answer the questions that affect the plan, then read its steps, assumptions and `Inputs:` line. Planning writes nothing and runs nothing, and needs no gate. `grill` calls `data-contract-check` itself when needed and reads the rules of `decision-status`, which only you can start.

## Tier 2: Run with approval

1. `/lucid-lab:init`, once per repository. Check that it covers your analysis paths.
2. `/lucid-lab:grill <your task>`. Read the plan and its `Inputs:` line.
3. Type `approve` in the same session. It approves the card shown last; `approve plan <hash>` picks an older one.
4. Run the approved steps as you usually do, or use `/lucid-lab:analyze <name>`.

Covered commands are denied until approved, changed pinned inputs block, and each run leaves a receipt. Default gated paths are `analysis/**` and `nbs/**`; default gated commands are `sbatch`, `snakemake` and `nextflow`. Type `mode harness <default|supervised|airlock|enforce|shadow>` (or `mode preview`) to tighten Mindful write scope and spawn guardrails in `.lucid-lab/harness.json` without editing JSON. For ungated throwaway pilots, prototypes, or open optimization, type `mode explore` and use `/lucid-lab:explore` (no `LUCID_LAB_EXPLORE=1` prefix needed; a 2-rule safety fuse protects `data/raw/` and git history, and new sessions auto-return to `mindful`). Details: [Approval gate](approval-gate.md).

## Tier 3: Verify reportable work

1. Review the code **before** you freeze it (`/lucid-lab:review`, or your own), and run the checks you choose. Every code edit belongs before the freeze.
2. Type `freeze <hash>`. It shows each script's diff since approval, which steps to rerun and which numbers moved. `approve` it, then rerun the covered steps.
3. `/lucid-lab:verify <hash>`. Read the failures and gaps, then confirm if you want the check saved under `<analysis>/provenance/`.

| Result | Meaning |
|---|---|
| `CONFORMS` | The checked record agrees with the approved plan |
| `CONFORMS_WITH_GAPS` | Some evidence or checks are missing |
| `DOES_NOT_CONFORM` | A blocking mismatch or failure was found |

Verification reads records; it never re-runs the analysis, and a match does not make the science valid. If a finding started in `mode explore`, run `hooks/ll verify promote <episode_id>` (read-only), return to `mode mindful`, and `/lucid-lab:grill` a fresh plan with new `Outputs:` before running and verifying — unpromoted explore outputs block `verify`. See [Verification](verification.md).

## Tier 4: Full project workflow

Add a tool when the project needs it. You do not need every skill.

| Need | Tool |
|---|---|
| A new repository, its style and environment pointer | `init repo` |
| A predictable analysis folder | `new-analysis` |
| An independent challenge before approval | `plan-review` |
| Questions only a PI or collaborator can answer | `grill questionnaire` |
| Open grill decisions you want to see with figures and consequences | `grill visual` |
| Continuity between sessions | `handoff` |
| A check that a fresh reader can follow the handoff or the report | `handoff test` |
| A quick, shareable read of whether a run answered the question | `report artifact <folder>` |
| Which analysis this session works on | `focus <folder>` |
| Ungated pilot experiments, prototypes, hillclimbing, or blinded arenas | `mode explore` + `explore` |
| Adjust Mindful autonomy or enforcement without editing JSON | `mode harness <default\|supervised\|airlock\|enforce\|shadow>` |
| What changed against the approved plan | `track-changes` |
| Park an idea / choose the next one | `ideas` / `ideas triage` |
| Stop a recurring mistake | `harden` |

`plan-review` sends a packet outside the machine only after you type `send packet <digest>`. Review never approves a run. The whole path, with a diagram and the two approval checkpoints, is in [the full workflow](guides/full-workflow.md).

```{toctree}
:hidden:
:caption: Guides
:maxdepth: 1

guides/full-workflow
guides/plan-an-analysis
guides/approve-and-run
guides/verify-and-provenance
guides/amend-freeze-rescope
guides/stay-oriented
guides/hand-off
guides/second-model-review
guides/harden-against-repeats
guides/with-mycelium-or-plain-repo
guides/develop-a-package
examples/index
```
