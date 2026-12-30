---
name: verify
description: "Check what ran against an approved grill plan, audit manuscripts, and write provenance. Subcommands: list, report, write, close, stale, status, diff, explore, promote, multiplicity, runs, refs, disclose, exercise, crate, reproduce, knobs, manuscript. Not for planning (grill) or code review."
---

# Lucid Lab: Verify

Check one approved plan against the gate's record of what ran, audit a manuscript's declared figures and tables (`verify manuscript`), and record the result as provenance once the user agrees. The script judges only what the records show; it never re-runs anything, and nothing here edits receipts or approvals. For what changed since approval, use `/lucid-lab:track-changes`.

## Synthetic review exercise (only when requested)

Run `<skill-dir>/../../hooks/ll verify exercise`. Keep the printed synthetic label. Ask what discrepancy the user finds, then run `exercise reveal`. Needs no gate, writes nothing. Never start without the user's request.

## 1. Find the plan

- `list`, `report`, `write`, `close`, `diff`, `multiplicity`, `explore`, and `promote` require `.lucid-lab/gate.json`. `stale`, `status`, `runs`, `refs`, `knobs`, and `manuscript` run without a gate.
- Use the hash the user gives, or list approved plans, newest first:

  ```bash
  <skill-dir>/../../hooks/ll verify list
  ```

  (Or `<skill-dir>/../../hooks/llpy - --plugin-root <skill-dir>/../.. list < <skill-dir>/scripts/verify.py` from stdin inside the repo; never run `verify.py` by path.)

## 2. Check, read-only

```bash
<skill-dir>/../../hooks/ll verify report <hash> [--analysis-dir <folder>] [--changed-only] [--strict-layers]
```

(`<skill-dir>/../../hooks/ll verify <hash>` works as shorthand; `--analysis-dir` overrides folder guessing; `--changed-only` skips pre-existing lint debt in unmodified files; `--strict-layers` fails `CONFORMS` when required L2–L4 `validation_recipe.md` rows lack receipts/hand-checks; `--json` gives raw output; `report <hash> --trace [ROW]` prints a read-only decision trace.)

What `report` checks (full rules in `references/verify-details.md`):

- **Execution & completion**: compares receipts against planned scripts and `sbatch` (`sacct`), Snakemake, and environment state; classifies `Outputs:` as `supported`, `candidate`, or unresolved/gap.
- **Lint (`scilintr`)**: checks Python, R (`scilintr::lint_project()`), `.ipynb` code cells, and `.qmd`/`.Rmd` `{r}`/`{python}` chunks using `.lucid-lab/tools.json` or `PATH`.
- **Default reasons & knobs**: checks `default:` rows via `plan-review/scripts/default_reasons.py` (`info`), and lists unnamed `UPPER_SNAKE` knobs (`knobs SCRIPT ...`).
- **Claims (`<!-- claims`)**: checks `value | file column [row]` in `<NAME>.md`, `Outputs:` Markdown files, or `--claims <path>` docs. Rounded matches pass; truncated matches are `verified-truncated`; contradictions or explore outputs block.
- **Citations**: checks DOIs, `PMID: <n>`, and `arXiv: <id>`. Offline is `not checked (offline)` (gap); `report <hash> --resolve-citations [--contact <email>]` queries Crossref, NCBI, and arXiv.
- **Decisions (`logs/decisions.tsv`)**: checks post-approval rows against plan IDs; empty/unmapped `plan_row` blocks as an unplanned impactful choice. A post-approval `explore:<ep>` detour row from an authorized episode with no explore-origin outputs records a `gap` (`CONFORMS_WITH_GAPS`, disclosing multiplicity), while an unauthorized episode or any unpromoted explore-origin output `BLOCK`s (`DOES_NOT_CONFORM`).
- **Explain (`<!-- explain -->`) & plot-first evidence**: checks `number | factor | figure path` against matched runs per [references/plot-first.md](references/plot-first.md) (and [../core/references/visualization-style.md](../core/references/visualization-style.md)); explore figures block.
- **Validation, Plan evidence, Recovery, Qualification**: evaluates `<!-- validation-bindings -->`, `<!-- plan-evidence -->`, multi-attempt recovery, and produces the **Qualification** table (`qualified` / `not qualified`) and `Verify status:` (`CONFORMS`, `CONFORMS_WITH_GAPS`, `DOES_NOT_CONFORM`).

Other read-only modes (see `references/verify-details.md` and `references/manuscript-audit.md`):

- `<skill-dir>/../../hooks/ll verify manuscript --config analysis/<name>/config/manuscript_checks.json` — check the declared figure and table contract, run from the repository root (`references/manuscript-audit.md`). For a manuscript's numbers and citations, use `report <hash> --claims <doc> --resolve-citations`.
- `<skill-dir>/../../hooks/ll verify stale [--content]` — sweep committed provenance for changed scripts, inputs, or outputs.
- `<skill-dir>/../../hooks/ll verify refs <path> [--sha SHA256]` — find saved plans pinning a file.
- `<skill-dir>/../../hooks/ll verify status` — overview table of all approved/verified plans.
- `<skill-dir>/../../hooks/ll verify explore` — list explore runs eligible for promotion in `grill`.
- `<skill-dir>/../../hooks/ll verify promote [episode_id]` — assemble a read-only promotion packet (`latest` by default) isolating one `mode explore` episode's receipts, `decisions.tsv` log, and `plans/tree.jsonl` runs for `/lucid-lab:grill`.
- `<skill-dir>/../../hooks/ll verify diff <old-hash> <new-hash>` — compare two plan versions row-by-row.
- `<skill-dir>/../../hooks/ll verify multiplicity <hash>` — count earlier plan revisions and explore runs.
- `<skill-dir>/../../hooks/ll verify runs [RESULTS_DIR]` — list `results/` / `outputs/` runs and symlinks.
- `<skill-dir>/../../hooks/ll verify disclose <hash>` — plain-text AI-use methods draft (`[source: ...]` / `[BLANK: ...]`).

### Deterministic provenance & 4-Layer Validation Recipe

Per [../core/references/scientific-rigor.md](../core/references/scientific-rigor.md) and [templates/validation_recipe.md](templates/validation_recipe.md):

- **Deterministic provenance**: flag any figure, table, or statistic not traced to a version-controlled script and a valid `gate` `receipt`, as well as any prose-computed statistic or AI-retouched output.
- **Independent 4-layer evaluation**: evaluate `templates/validation_recipe.md` layer by layer. Auto-populate **Layer 1 (Implementation)** from `gate` `receipt`s, `data-contract-check`, and test runs; require explicit `receipt`s or signed `user` hand-checks for **Layer 2 (Biological/Scientific)**, **Layer 3 (Robustness)**, and **Layer 4 (Clean-Env)**.
- **No roll-up across layers**: never roll a Layer 1 pass into an overall pass when Layers 2–4 have unchecked items—surface every unchecked item explicitly as a `gap`.

## 3. Report to the user

- Start with the five summary rows (`Ran as planned`, `Numbers match`, `Code checks`, `Not checked`, `Next`), then `Verify status:` and each `block` and `gap` finding. Never paste the plan or `Plan status:` into the reply.
- Do not fix files or re-run scripts in this skill; leave fixes to the user or `grill`.
- For `<!-- reproduce -->` checks, run `<skill-dir>/../../hooks/ll verify reproduce --analysis-dir <folder> [--claims DOC]`: report `reproduced`, `unreproduced` (dropped), and `inconclusive` lists as printed.

End the summary with three lines, and put in each one only what the report supports:

- **Established:** what the receipts and outputs do show — which planned steps ran under the approved plan, and which quoted numbers match their cells.
- **Still uncertain:** every gap, unknown or non-integer exit, unverified claim and unbound choice that remains, named as the report names it.
- **Next insight:** the one check, input or re-run that would close the largest gap, or the choice the user now has to make.

A line no check supports is not a summary: never move a gap into **Established**, and never offer a **Next insight** that is an analysis you would run without a plan.

When writing findings or a report in a gated repository, declare quoted numbers in a claims block:

```markdown
<!-- claims
8 | outputs/summary.tsv n_hits
0.016234 | outputs/de_results.tsv padj SIGLEC1
24 | outputs/samples_used.tsv rows
-->
```

## 4. Write provenance, after the user confirms

Ask once whether to record this check, naming the analysis folder and status. If `.lucid-lab/gate.json` sets `confirm_writes` to true, run `<skill-dir>/../../hooks/llpy <skill-dir>/../../hooks/confirm_write.py prepare --kind verify-write --target <folder>` first and wait for `confirm write <id>`. Then run:

```bash
<skill-dir>/../../hooks/ll verify write <hash> --analysis-dir <folder>
```

Or run the one-turn close flow (shows changed-script diff summary, runs the 3 core checks, and writes the provenance bundle after confirmation or `--yes`):

```bash
<skill-dir>/../../hooks/ll verify close <hash> [--analysis-dir <folder>] [--yes]
```

It writes `<folder>/provenance/` (`plan-<hash>.md`, `receipts-<hash>.jsonl`, `outputs-<hash>.tsv`, `validation-<hash>.json`, `verify-<hash>.md`, `lint-<hash>.txt`, `env-<hash>.txt`, `pip-<hash>.txt`, `PROVENANCE.md`) and updates the analysis doc's `## Outputs` table. To export a Process Run RO-Crate, confirm again and run `<skill-dir>/../../hooks/ll verify crate <hash> --analysis-dir <folder>` (`references/crate.md`).

## Package and tool release checks

For package or reusable-tool releases ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md), `10.1371/journal.pcbi.1015015`), pair `knobs` (buried defaults, Tips 3, 8), `report <hash> --resolve-citations` (primary-source citations, Tip 8), `disclose <hash>` (transparent AI declaration for upstream PRs and releases, Tips 2, 10), and `crate` + `reproduce` (independent third-party clean-environment reproduction from public docs, Tip 10). Report **Verification** separately from **Validation** alongside the release maturity status (`experimental`, `maintained`, or `deprecated`).

## 5. Hand off

- Record the verify status and "Decisions to record" in `.living/` through Mycelium's normal logging.
- If deeper code-vs-plan review is needed, give `/lucid-lab:review <folder>`.
- End with one line: the status and the next action.
