# Analysis Layout Reference & Legacy Run-Folder Migration

Detailed scaffold conventions and `--migrate` instructions for `/lucid-lab:new-analysis`.

## Layout & Stub Conventions

- **`<NAME>.md`** (or `README.md` outside `.living/`): holds purpose, status, datasets, steps, open questions, and outputs. **Key Findings** links each conclusion to its inspected plot and panel, cites its `.living/findings` ID once crystallized, and ends with ``[agent-derived: `outputs/<file>`]`` (or an explicit `table fallback: <reason>`). `/lucid-lab:analyze` reads it and its post-action hook updates it.
- **`plans/PLAN.md` & `plans/TRACKER.md`:** revise `PLAN.md` in place (never create a second plan file) and log changes/statuses in `TRACKER.md`. Project-wide todos stay in `todo/`.
- **`code/theme.R` & `code/theme.py`:** set the plot theme, enforce label-keyed `PALETTE` (failing loudly on unmapped labels), and provide `save_panel(p, dir, stem)` writing Cairo PDF + PNG at 89 x 70 mm.
  - *Learned rule precedence:* reads active lucid-coder `fig.theme` rules (`node <lucid-coder>/scripts/rules.js list --status active --json`, read-only; highest id wins; rejects `;`, backticks, `system(`).
  - *Fallback:* `ggpubr::theme_pubr(base_size = 8)` (R) or plotnine `theme_classic(base_size=8)` (Python), printing why it fell back. Missing ggplot2/theme package/plotnine fails loudly at source/import time.
- **Stub style:** every stub (`.R`, `.py`, notebook, figure step, panel) opens with Purpose/Run/Inputs/Outputs, a `# Parameters ---` block, 80-column block dividers in run order, and session info last (`sessionInfo()` in R; imported `sys.modules` versions in Python). Stubs stop on purpose until implemented.
- **Numbered steps & helpers:** steps live in `code/` and run from the analysis folder (`source("code/<helper>")`). Adding a new step requires: (1) next number, (2) Snakefile rule, (3) Steps row in `<NAME>.md`, and (4) `plans/TRACKER.md` row.
  - *marimo steps (`NN_name.marimo.py`):* plain Python files executed headless by the Snakefile with `PYTHON` and edited with `marimo edit`; `marimo export html` executes the notebook and is a gated run.
  - *qmd steps (`--format=qmd`, `--lang=r|python`):* rendered via `_quarto.yml` (`execute-dir: project`) into `outputs/NN_name/NN_name.html` next to `.rds`/`.parquet`; no `reports/<name>.qmd` is written when every step is qmd. Heavy fits write to `outputs/NN_name/` so figure edits do not refit.
- **`outputs/`:** one folder per script (`outputs/NN_name/NN_name.ext`, `figures/NN_x.png`, `source_data/NN_x.tsv`, `tables/NN_x.tsv`, plus `outputs/NN_name/logs/` and executed `NN_name.ipynb`) and `outputs/numbers.json` (`register_value`). Notebooks/qmd/figure scripts receive `STEP_DIR` and `OUTPUTS` (`RUN_DIR` is retired). Reruns overwrite the step folder in place; older `run_<date>` (`RUN.txt` + `outputs/current`) and flat layouts remain readable.
- **`run.sh` & `run.sbatch`:** `run.sh` runs Snakemake and appends an entry (`## <YYYY-MM-DD HH:MM> <git short hash>[ dirty] <ok|failed>`) to `logs/CHANGES.md` listing changed `code/` hashes (`logs/.code-hashes.tsv`) and rewritten `outputs/<stem>/` folders (`-n` dry runs log nothing; failed runs preserve `.code-hashes.tsv`). `run.sbatch` submits `run.sh` to SLURM with logs in `logs/slurm-%x-%j.out`.
- **`reports/` & `data/SOURCES.md`:** `reports/<name>.qmd` is filled by `/lucid-lab:report` (Mycelium LaTeX PDF sits beside it as `<name>-report.tex`); `reports/README.md` tracks which step folders fed each report. `data/SOURCES.md` lists every `--data` link, whether `data/DATA_MANIFEST.md` tracks it, and its pinning plan.
- **Manuscript panels (`--panels`):** creates `code/plot_<panel>` (exporting `outputs/panels/source_data/<panel>.tsv` before plotting), `config/figure_map.tsv`, and `config/manuscript_checks.json`. Retrofit existing folders safely (keeps existing files byte-for-byte). Check from repo root with `<skill-dir>/../../hooks/ll verify manuscript --config <dest>/config/manuscript_checks.json`.
- **Pipeline-skill wrappers (`--wrapper=NN_name:skill-name`):** adds `code/NN_name.sh` (resolving `LUCID_CODER_ROOT` at runtime, staging into `outputs/NN_name.new` before replacing `outputs/NN_name/`), a plan row, and a `TRACKER.md` row (`SNN`); not in the Snakefile by default.
- **Interpreters & dry runs:** `bash run.sh -n` passes the gate without a plan (Snakefile top-level Python still runs; `--dry-run` still needs a plan). `lucid-coder.yaml` (`env.r`, `env.python`, or pixi `<prefix>/bin/...` / `.pixi/envs/<name>`) sets Snakefile defaults when paths exist; `--config rscript=...` overrides per run. If a pixi env lacks Rscript/python, run `pixi run -e <name> bash run.sh`.

## Migrate a Run-Folder Analysis (`--migrate`)

Use only when the user asks to move an older analysis (`Snakefile` with `RUN`/`OUT`/`BASE` block and `outputs/run_<date>_<slug>/` folders) to step folders. Never migrate unasked, and never touch the live files until the user reads the diff.

1. **Write `.new` previews.** From the repository root, stdin form with `--flag=value`:

   ```bash
   <skill-dir>/../../hooks/llpy - --dest=<existing analysis> --migrate [--dry-run] \
     --templates=<skill-dir>/templates < <skill-dir>/scripts/new_analysis.py
   ```

   Writes `Snakefile.new`, `run.sh.new`, `run.sbatch.new`, `_quarto.yml.new` (if present), and `MIGRATE.md`, printing the `Snakefile` diff. Never edits originals, touches `code/`, or deletes run folders.
2. **Review with the user.** Inspect the diff and `MIGRATE.md`: resolve every `# MIGRATE: check` line in `Snakefile.new` and review the `code/` cross-step read checklist (`dirname(`, `base_dir`, `RUN_DIR`), `.gitignore` notes, and mixed-layout warning.
3. **Apply (`--apply`).** Re-run with `--migrate --apply`. Under the scaffold lock, renames originals to `*.pre-0.27` and installs the `.new` files (including user edits). Refuses if `*.pre-0.27` already exists.
4. **Seed outputs (`--seed`).** Add `--seed=step=run,step=run` (step = stem, rule name, or number; run = folder under `outputs/`) to copy declared rule outputs into `outputs/<stem>/`, write `outputs/.layout`, and log a `migrated` entry in `logs/CHANGES.md` (copies only, skips existing files; repeatable via `--migrate --seed=...`).

Refuses folders without a `Snakefile`, folders already containing `outputs/.layout`, and symlinked `code/` or `outputs/`. `--dry-run` reports `would ...` and writes nothing.
