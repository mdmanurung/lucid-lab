---
name: verify
description: "Check what ran against an approved grill plan, audit manuscripts, and write provenance. Subcommands: list, report, write, stale, status, diff, explore, multiplicity, runs, refs, disclose, exercise, crate, reproduce, knobs, manuscript. Not for planning (grill) or code review."
---

# Mycelium Extra: Verify

Check one approved plan against the gate's record of what ran, audit manuscript claims (`verify manuscript`), and record the result as provenance once the user agrees. The script judges only what the records show; it never re-runs anything, and nothing here edits receipts or approvals. For what changed since approval, use `/mycelium-extra:track-changes`.

## Synthetic review exercise (only when requested)

Run `<skill-dir>/../../hooks/mx verify exercise`. Keep the printed synthetic label. Ask what discrepancy the user finds, then run `exercise reveal`. Needs no gate, writes nothing. Never start without the user's request.

## 1. Find the plan

- `list`, `report`, `write`, `diff`, `multiplicity`, and `explore` require `.mycelium-extra/gate.json`. `stale`, `status`, `runs`, `refs`, `knobs`, and `manuscript` run without a gate.
- Use the hash the user gives, or list approved plans, newest first:

  ```bash
  hooks/mx verify list
  ```

  (Or `<skill-dir>/../../hooks/mxpy - --plugin-root <skill-dir>/../.. list < <skill-dir>/scripts/verify.py` from stdin inside the repo; never run `verify.py` by path.)

## 2. Check, read-only

```bash
hooks/mx verify report <hash> [--analysis-dir <folder>]
```

(`hooks/mx verify <hash>` works as shorthand; `--analysis-dir` overrides folder guessing; `--json` gives raw output; `report <hash> --trace [ROW]` prints a read-only decision trace.)

What `report` checks (full rules in `references/verify-details.md`):

- **Execution & completion**: compares receipts against planned scripts and `sbatch` (`sacct`), Snakemake, and environment state; classifies `Outputs:` as `supported`, `candidate`, or unresolved/gap.
- **Lint (`scilintr`)**: checks Python, R (`scilintr::lint_project()`), `.ipynb` code cells, and `.qmd`/`.Rmd` `{r}`/`{python}` chunks using `.mycelium-extra/tools.json` or `PATH`.
- **Default reasons & knobs**: checks `default:` rows via `plan-review/scripts/default_reasons.py` (`info`), and lists unnamed `UPPER_SNAKE` knobs (`knobs SCRIPT ...`).
- **Claims (`<!-- claims`)**: checks `value | file column [row]` in `<NAME>.md`, `Outputs:` Markdown files, or `--claims <path>` docs. Rounded matches pass; truncated matches are `verified-truncated`; contradictions or explore outputs block.
- **Citations**: checks DOIs, `PMID: <n>`, and `arXiv: <id>`. Offline is `not checked (offline)` (gap); `report <hash> --resolve-citations [--contact <email>]` queries Crossref, NCBI, and arXiv.
- **Decisions (`logs/decisions.tsv`)**: checks post-approval rows against plan IDs; empty/unmapped `plan_row` blocks as an unplanned impactful choice.
- **Explain (`<!-- explain -->`)**: checks `number | factor | figure path` against matched runs; explore figures block.
- **Validation, Plan evidence, Recovery, Qualification**: evaluates `<!-- validation-bindings -->`, `<!-- plan-evidence -->`, multi-attempt recovery, and produces the **Qualification** table (`qualified` / `not qualified`) and `Verify status:` (`CONFORMS`, `CONFORMS_WITH_GAPS`, `DOES_NOT_CONFORM`).

Other read-only modes (see `references/verify-details.md` and `references/manuscript-audit.md`):

- `hooks/mx verify manuscript --manuscript <path>` — audit manuscript `<!-- claims`, citations, and provenance links (`references/manuscript-audit.md`).
- `hooks/mx verify stale [--content]` — sweep committed provenance for changed scripts, inputs, or outputs.
- `hooks/mx verify refs <path> [--sha SHA256]` — find saved plans pinning a file.
- `hooks/mx verify status` — overview table of all approved/verified plans.
- `hooks/mx verify explore` — list explore runs eligible for promotion in `grill`.
- `hooks/mx verify diff <old-hash> <new-hash>` — compare two plan versions row-by-row.
- `hooks/mx verify multiplicity <hash>` — count earlier plan revisions and explore runs.
- `hooks/mx verify runs [RESULTS_DIR]` — list `results/` / `outputs/` runs and symlinks.
- `hooks/mx verify disclose <hash>` — plain-text AI-use methods draft (`[source: ...]` / `[BLANK: ...]`).

## 3. Report to the user

- Start with the five summary rows (`Ran as planned`, `Numbers match`, `Code checks`, `Not checked`, `Next`), then `Verify status:` and each `block` and `gap` finding. Never paste the plan or `Plan status:` into the reply.
- Do not fix files or re-run scripts in this skill; leave fixes to the user or `grill`.
- For `<!-- reproduce -->` checks, run `hooks/mx verify reproduce --analysis-dir <folder> [--claims DOC]`: report `reproduced`, `unreproduced` (dropped), and `inconclusive` lists as printed.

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

Ask once whether to record this check, naming the analysis folder and status. If `.mycelium-extra/gate.json` sets `confirm_writes` to true, run `hooks/confirm_write.py prepare --kind verify-write --target <folder>` first and wait for `confirm write <id>`. Then run:

```bash
hooks/mx verify write <hash> --analysis-dir <folder>
```

It writes `<folder>/provenance/` (`plan-<hash>.md`, `receipts-<hash>.jsonl`, `outputs-<hash>.tsv`, `validation-<hash>.json`, `verify-<hash>.md`, `lint-<hash>.txt`, `env-<hash>.txt`, `pip-<hash>.txt`, `PROVENANCE.md`) and updates the analysis doc's `## Outputs` table. To export a Process Run RO-Crate, confirm again and run `hooks/mx verify crate <hash> --analysis-dir <folder>` (`references/crate.md`).

## 5. Hand off

- Record the verify status and "Decisions to record" in `.living/` through Mycelium's normal logging.
- If deeper code-vs-plan review is needed, give `/mycelium-extra:review <folder>`.
- End with one line: the status and the next action.
