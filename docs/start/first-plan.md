# Quickstart

Plan, approve, run, and verify one analysis in about ten minutes. Commands use Claude Code and OpenCode's `/lucid-lab:` prefix (in Codex, use `$lucid-lab:`).

![Six steps: install, enable the gate, plan, type approval, run covered steps, and verify recorded evidence.](../figures/first-plan.svg)

## 1. Install

Requires Python 3.12 or later. Install for your host and restart it:

```bash
# Claude Code
claude plugin marketplace add mdmanurung/lucid-lab
claude plugin install lucid-lab@lucid-lab

# Codex (CLI 0.160.0+; then trust hooks in the desktop app)
codex plugin marketplace add mdmanurung/lucid-lab
codex plugin add lucid-lab@lucid-lab

# Antigravity (CLI 1.6.0+)
agy plugin install /path/to/lucid-lab
```

See [Installation](../installation.md) for OpenCode config, Codex desktop hook approval, `LUCID_LAB_PYTHON` on older systems, and upgrading legacy `mycelium` or `mycelium-extra` repositories.

## 2. Turn on the gate (once per repository)

```text
/lucid-lab:init
```

`init` writes `.lucid-lab/gate.json` and updates `.gitignore`. By default it gates scripts under `analysis/**` and `nbs/**` and job commands (`sbatch`, `snakemake`, `nextflow`). Pass `--harness supervised` or `--harness airlock` during `init` (or type `mode harness <default|supervised|airlock|enforce|shadow>` later) to configure Mindful write-scope and spawn guardrails without editing JSON. Skip this step if you only want `grill` plans without execution gating.

## 3. Plan

```text
/lucid-lab:grill Test whether the day 28 minus day 0 change differs between the vaccine and placebo arms.
```

`grill` reads your repository, asks only the decisions you own, and ends with a plan table and `Plan status: READY` (or `READY_WITH_ASSUMPTIONS` / `DECISION_REQUIRED`). Nothing runs.

## 4. Approve

The Stop hook displays a one-screen **card** with an 8-character hash. Check the choices and `Inputs:` files, then type:

```text
approve
```

Only the exact word `approve` (or `approve plan <hash>`) grants execution. Covered runs stay blocked until you approve.

## 5. Run

Ask the agent to run the approved steps (or use `/lucid-lab:analyze`). Each covered run leaves a receipt in `.lucid-lab/receipts.jsonl`. Type `mode harness <default|supervised|airlock|enforce|shadow>` (or `mode preview`) to adjust Mindful write scope and spawn guardrails without editing JSON. For ungated throwaway pilots, prototypes, or open optimization, type `mode explore` (and use `/lucid-lab:explore`): no approval cards or env prefixes are needed, a 2-rule safety fuse protects `data/raw/` and git history, and new sessions auto-return to `mindful`. To turn an exploratory finding into reportable work, run `hooks/ll verify promote <episode_id>`, type `mode mindful`, and `/lucid-lab:grill` a fresh plan with new `Outputs:`.

## 6. Verify

```text
/lucid-lab:verify <hash>
```

Read the five summary rows and status: `CONFORMS`, `CONFORMS_WITH_GAPS`, or `DOES_NOT_CONFORM`. Unchecked items always show as gaps, never passes. Confirm if you want provenance saved under `<analysis>/provenance/`.

## Add depth only when you need it

| When you need… | Read next |
|---|---|
| Gradual adoption across 4 tiers | [Usage tiers](../usage.md) |
| Persistent `.living/` decisions, learnings, and claim ledger | [Living repositories and plain repos](../guides/with-mycelium-or-plain-repo.md) |
| Iterative R/Python package & tool development | [Develop a package](../guides/develop-a-package.md) |
| 4-layer scientific validation (`L1`–`L4`) and anti-slop guardrails | [Validation recipes](../validation-recipes.md) |
| A full real transcript or limits | [A worked example](../example.md) · [What is not guaranteed](../concepts/not-guaranteed.md) |
| Details of each loop step | [The method](method.md) · [Plan](../plan.md) · [Approve](../approve.md) · [Verify](../verify.md) |
