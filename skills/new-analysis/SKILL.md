---
name: new-analysis
disable-model-invocation: true
description: Scaffold a new analysis folder for Mycelium (code stubs, plot theme, plan, Snakefile, run.sh; one overwritten output folder per script).
---

# Lucid Lab: New analysis

Create the folder a new analysis lives in using Mycelium's analysis doc template, `outputs/`, `reports/`, and `run.sh`, plus numbered steps run by a Snakefile, a single plan, a tracker, a Quarto report skeleton, and symlinked `data/` and shared code. The layout contract is in [../../docs/concepts/analysis-layout.md](../../docs/concepts/analysis-layout.md); full stub details and `--migrate` instructions live in [references/migrate-and-layout.md](references/migrate-and-layout.md).

```
analysis/<name>/
├── README.md             the analysis doc (<NAME>.md in a Mycelium repository)
├── Snakefile  run.sh  run.sbatch
├── code/      01_prepare.R  02_fit.R  03_show.R  theme.R  theme.py  plot_<panel>.R  NN_<skill>.sh  <shared-code links>
├── data/      <links only>  SOURCES.md
├── plans/     PLAN.md (the draft)  TRACKER.md
├── config/    figure_map.tsv  manuscript_checks.json      (--panels only)
├── reports/   README.md  <name>.qmd  report.scss  report-dark.scss
├── outputs/   <script stem>/  one folder per script (01_prepare/, 02_fit/ ...), overwritten on rerun; numbers.json
└── logs/      CHANGES.md  .code-hashes.tsv  SLURM output
```

Each script writes to `outputs/<script stem>/` (overwritten on rerun); `run.sh` appends to `logs/CHANGES.md`; `provenance/` appears when `verify` writes. After creating the folder, tell the user: then type `focus analysis/<name>`.

## 1. Gather

Take these from the user's message. Ask only if the destination is missing; the aim is settled in section 2. Asking before writing is the agent's instruction, not a gate rule.

- **Destination:** `analysis/<name>/` (lowercase-with-hyphens, `-v2` for a new iteration) in a `.living/` repo; another path (e.g. `nbs/<group>/<NN_name>/`) works via a manifest pointer.
- **Steps:** user's list or default `01_prepare.R,02_fit.R,03_show.R` (`NN_name.{R,py,ipynb,qmd,marimo.py}`), set globally with `--format=R|py|ipynb|qmd|marimo` (or `step_format` in `.lucid-lab/gate.json`; `--lang=r|python` for `qmd`). A `NN_show` figure step writes `figures/NN_show.{png,pdf}` and `source_data/NN_show.tsv` under `outputs/NN_show/`, sourcing `code/theme.R|py` and following [../core/references/visualization-style.md](../core/references/visualization-style.md) (`PaCMAP`, `PCA`, `boxplots`, `violins`, `scatter`, `heatmaps`) and [../core/references/workflow-guide.md](../core/references/workflow-guide.md) (`{targets}` store vs. `format = "file"`).
- **Links:** `--data=` (prefer under `data/`) and `--code=` (`algorithms/`, `src/`, `R/`). Folders hold symlinks only; never copy earlier work.
- **Manuscript panels & wrappers (optional):** `--panels=Fig1a.R,Fig1b.py` adds `code/plot_<panel>`, `config/figure_map.tsv`, and `config/manuscript_checks.json` (safe to retrofit on existing folders); `--wrapper=NN_name:skill-name` (new scaffold only) adds `code/NN_name.sh` for pipeline skills. Details in [references/migrate-and-layout.md](references/migrate-and-layout.md).

## 2. Aim: ask, restate, check

1. **Ask:** quote the user's question verbatim if given, else ask for their aim and hoped-for claim in one free-text message (no drafted example).
2. **Restate:** show their words verbatim beside one tidier restatement keeping their meaning. Never write it before they answer.
3. **Check (read-only via reads/`rg`, no probes/scripts):** check `.living/findings`, `analysis/ANALYSIS_MANIFEST.md`, `data/DATA_MANIFEST.md`, and `GLOSSARY.md`; run a **Capability-Gap Check** confirming no existing repo module or ecosystem package (CRAN, Bioconductor, PyPI, Conda) already solves the task; audit key assumptions using [../grill/references/analysis-decisions.md](../grill/references/analysis-decisions.md) and [../core/references/scientific-rigor.md](../core/references/scientific-rigor.md).
4. **Refine:** ask at most three user-owned questions in one `grill` round (`Q1`, evidence, options, `Recommended:` following package-defaults-first).
5. **Confirm:** present the refined aim with explicit **Artifact Class** (`exploratory`, `analysis-pipeline`, or `reusable-package`), **Pre-Specified Claims & Acceptance Criteria** (initializing [../verify/templates/validation_recipe.md](../verify/templates/validation_recipe.md) `L1`–`L4` at `gap`), assumptions with checked/user/unverified status, and the **EDA Firewall** (`mode explore` runs stay `exploratory` and non-reportable until promoted with `<skill-dir>/../../hooks/ll verify promote <episode_id>` into an approved Mindful plan and re-run under `gate`). Wait for confirmation before writing.

## 3. Dry run, then create

Run from the repository root, from stdin, with every option as `--flag=value` (a bare `analysis/...` path is read as a script run and blocked; never run by path):

```bash
<skill-dir>/../../hooks/llpy - --dest=analysis/<name> [--steps=01_a.R,02_b.py,03_c.ipynb,04_d.qmd] [--format=R|py|ipynb|qmd|marimo] [--lang=r|python] [--data=PATH ...] [--code=PATH ...] [--panels=Fig1a.R,...] [--wrapper=04_de:pseudobulk-de] \
  --templates=<skill-dir>/templates --dry-run < <skill-dir>/scripts/new_analysis.py
```

Check every line: fix any `refused:` input and stop to ask on `WARNING: git ignores ...`. Then re-run without `--dry-run`. The analysis doc uses `skills/core/templates/analysis-readme.md` (via `.mycelium/plugin-root`, bundled copy, or `--doc-template=`), named `<NAME>.md` inside `.living/` repos or `README.md` elsewhere.

## 4. Fill

Use Edit on the scaffolded files. Follow [../verify/references/plot-first.md](../verify/references/plot-first.md) (plot-first evidence) and keep that rule in the analysis doc so `/lucid-lab:analyze` reads it.

- **`<NAME>.md`:** write Purpose from section 2 (verbatim user aim + claim tagged `[human-stated]`, confirmed aim, assumptions with status) and fill the Steps "Does" column.
- **`plans/PLAN.md` & `plans/TRACKER.md`:** copy in an approved `grill` brief if present; otherwise put the confirmed aim, `Artifact class:`, Pre-Specified Claims & Acceptance Criteria (`L1`–`L4` at `gap`), and EDA Firewall warning in `PLAN.md` Objective.
- Do not write `.living/`, `analysis/ANALYSIS_MANIFEST.md`, or anything outside the new folder (the empty `.<name>.scaffold.lock` in the parent is expected).

## 5. Layout conventions & `--migrate`

Tell the user the essentials once (`<NAME>.md` Key Findings with `[agent-derived: outputs/<file>]`, single `PLAN.md` revised in place, `code/theme.R|py` with learned-rule precedence, `outputs/<stem>/` overwritten per rerun, `logs/CHANGES.md`). Full stub/theme/qmd/panel/wrapper rules and the `--migrate` / `--apply` / `--seed` workflow for moving legacy `outputs/run_<date>_<slug>/` analyses to step folders are in [references/migrate-and-layout.md](references/migrate-and-layout.md). Never run `--migrate` unasked.

## 6. Report and hand off

- List created files, doc template source, and any warnings. Note that each R step opens with a `scilintr stage` line (`# STAGE: blind_qc|selection|evaluation|library` is the user's choice).
- Give next steps: (1) `/lucid-lab:grill` to plan/approve runs, (2) `/lucid-lab:analyze <name>` to execute and update `ANALYSIS_MANIFEST.md`, (3) a freeze run plan (`grill` `references/run-plans.md`) before reportable runs.
- Note that `bash run.sh -n` passes the gate without a plan ([approval gate](../../docs/approval-gate.md); `--dry-run` still needs one), and that `lucid-coder.yaml` sets Snakefile interpreters automatically when present. Offer to commit the new folder.
