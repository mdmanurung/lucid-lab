# User guide

Lucid Lab combines a four-step approval and verification loop with dual-mode execution (`mode
mindful` and `mode explore`) and optional `.living/` project memory. This guide explains how each
mechanism works, how to adopt features incrementally, and what the tool does and does not
guarantee.

:::{figure} ../figures/usage-tiers.svg
:align: center
:alt: Planning is the first tier. Add approval and receipts for execution, freeze and verification for reportable work, and project continuity tools when needed.
:class: img-fluid
:::

## The core loop

| Stage | Page | What it covers |
|---|---|---|
| 1. Plan | [Plan](../plan.md) | Sourced plan tables (`user`, `repo:`, `inherited:`, `default:`), `explain`/`challenge`, and `grill` modes |
| 2. Approve | [Approve](../approve.md) | One-screen approval cards, explicit typed consent, input/script pinning, and `freeze` |
| 3. Verify | [Verify](../verify.md) | Comparing receipts against the approved plan, `CONFORMS` vs `CONFORMS_WITH_GAPS` vs `DOES_NOT_CONFORM`, and `provenance/` |
| 4. Hand off | [Hand off](../handoff.md) | Short `HANDOFF.md` briefs, `focus`/`where` orientation, and `handoff resume` |

## Dual mode and adoption tiers

| Topic | Page | What it covers |
|---|---|---|
| Adoption path | [Usage tiers](../usage.md) | Four incremental tiers from planning-only (`grill`) to full dual-mode project workflows (`mode explore`, `mode harness`) |
| Rationale | [Why it works this way](../why.md) | Why fluent agents fail quietly, keeping the same habits without the plugin, and [What Lucid Lab is](../start/what-it-is.md) |
| Habits | [The method](../start/method.md) | Tool-independent research hygiene practices behind the plugin |

## Concepts, control, and validation

| Topic | Page | What it covers |
|---|---|---|
| Jobs map | [The five jobs](../concepts/jobs.md) | Four primary entry verbs, all 20 skills, typed commands, and hooks mapped to five researcher jobs |
| Control model | [The control model](../concepts/control-model.md) | Seven promises governing what the tool enforces versus advises |
| Gaps & honesty | [Gaps and passes](../concepts/gaps-and-passes.md) | Why unchecked items stay visible as gaps and never pass silently |
| Threat model | [What is not guaranteed](../concepts/not-guaranteed.md) | Plain-language limits: cooperative control, untraced command forms, and scientific judgement |
| Gate & verification | [Approval gate](../approval-gate.md) · [Verification](../verification.md) | Detailed rules for gating, pinned inputs, receipts, qualification, and provenance writes |
| Validation & audit | [Validation recipes](../validation-recipes.md) · [Focus & track changes](../focus-and-track-changes.md) · [Five Safes](../five-safes.md) | 4-layer validation (`L1`–`L4`), single-cell `R1`–`R5` bindings, durable journal checkpoints, and disclosure consent |
| Layout & memory | [The analysis layout](../concepts/analysis-layout.md) · [Living project memory](../mycelium-integration.md) | Shared folder layout and the absorbed Mycelium `.living/` memory and convention-pack layer |

## Task guides

| Task | Guide |
|---|---|
| Run an end-to-end reportable analysis | [Full analysis workflow](../guides/full-workflow.md) |
| Turn a research question into a sourced plan | [Plan an analysis](../guides/plan-an-analysis.md) |
| Enable the gate and execute approved steps | [Approve and run](../guides/approve-and-run.md) |
| Check records and publish provenance | [Verify and record provenance](../guides/verify-and-provenance.md) |
| Edit scripts mid-analysis, freeze, or re-scope | [Amend, freeze, re-scope](../guides/amend-freeze-rescope.md) |
| Track multi-analysis focus and drift | [Stay oriented: focus and track changes](../guides/stay-oriented.md) |
| Resume cleanly in a fresh session | [Hand off to a fresh session](../guides/hand-off.md) |
| Challenge a plan with Codex and Biomni | [Ask a second model to review a plan](../guides/second-model-review.md) |
| Turn recurring `.living/` learnings into tests | [Harden against repeated mistakes](../guides/harden-against-repeats.md) |
| Choose between `.living/` and plain git | [Living repositories and plain repositories](../guides/with-mycelium-or-plain-repo.md) |
| Iterate on R or Python scientific packages | [Develop a package](../guides/develop-a-package.md) |

## Glossary

::::{tab-set}

:::{tab-item} Plan

A numbered table produced by `grill` before covered work runs. Only the **Step** column grants
execution; every consequential choice names its source (`user`, `repo:`, `inherited:`, or
`default:`), and the `Inputs:` line lists the files that approval pins.
:::

:::{tab-item} Card

A one-screen summary displayed by the Stop hook when a plan ends with `Plan status: READY` or
`READY_WITH_ASSUMPTIONS`. Its 8-character **hash** names the plan for `approve`, `freeze`, and
`verify`.
:::

:::{tab-item} Gate

A host hook that inspects covered shell commands (`analysis/**`, `nbs/**`, `sbatch`, `snakemake`,
`nextflow` by default), denies unapproved runs in `mode mindful`, and writes a receipt for each
allowed run. It catches execution mistakes; it is not a security boundary.
:::

:::{tab-item} Receipt

A JSONL record appended to `.lucid-lab/receipts.jsonl` after each covered run: the active approval,
script fingerprint, git state, environment metadata, exit status and source, and changed outputs.
`verify` reads receipts rather than chat transcripts.
:::

:::{tab-item} Gap

Any check, input, or exit status that nobody could verify (for example a missing tool, prose-only
Validation cell, or unrecorded exit code). Lucid Lab reports gaps explicitly (`CONFORMS_WITH_GAPS`)
and never treats an unchecked item as a pass.
:::
::::

::::{tab-set}

:::{tab-item} Mindful mode

The default gated mode (`mode mindful`). Covered runs require an approved plan card, and
`.lucid-lab/harness.json` (`mode harness default|supervised|airlock`) controls write scope,
spawn caps, and cross-vendor review guardrails.
:::

:::{tab-item} Explore mode

A session-scoped ungated mode (`mode explore`) for empirical pilot tests, prototypes,
hillclimbing, and blinded arenas (`/lucid-lab:explore`). A 2-rule safety fuse protects `data/raw/`
and git history, new sessions auto-return to `mindful`, and exploratory outputs stay
non-reportable until promoted with `verify promote` and re-run under an approved plan.
:::

:::{tab-item} Living memory

An optional `.living/` directory initialized by `/lucid-lab:core living-init` (absorbed from
Mycelium 0.11.0, MIT) storing `decisions.md`, `learnings.md`, `claims.json`, convention packs, and
data-lineage manifests. Plain git repositories work without it.
:::
::::

```{toctree}
:maxdepth: 2
:hidden:

../why
../plan
../approve
../verify
../handoff
../usage
../concepts/jobs
```
