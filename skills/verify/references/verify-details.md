# Verify: Detailed Rules and Subcommands

This reference holds the full specification for `verify.py` checks, report sections, and read-only subcommands.

## Subcommands covered here

- `report <hash> [--analysis-dir DIR] [--trace [ROW]] [--claims PATH] [--resolve-citations] [--contact EMAIL] [--require-reportable] [--instance ID] [--json]`
- `stale [--content] [--json]`
- `refs <path> [--sha SHA256] [--json]`
- `status [--json]`
- `explore [--session ID | --all] [--json]`
- `diff <old-hash> <new-hash>`
- `multiplicity <hash> [--json]`
- `runs [RESULTS_DIR] [--json]`
- `disclose <hash> [--analysis-dir DIR]`
- `knobs SCRIPT [SCRIPT ...]`

## Lint (`scilintr`), claims, citations, decisions, knobs, and explain

- **scilintr**: runs `scilintr` on Python and `Rscript -e 'scilintr::lint_project(...)'` on R across the analysis folder (skipping outputs, logs, provenance). Extracts code cells from `.ipynb` (`<notebook>.ipynb[code cell N]:<line>`) and `{r}`/`{python}` chunks from `.qmd`/`.Rmd` (`<doc>.qmd:<line>`), plus `child=` / `knitr::read_chunk()` files. A threshold finding is `info` when every number on its line matches a Choice cell for that script; remaining findings or unreasoned R `ANALYSIS_OK` waivers block. Paths come from `.lucid-lab/tools.json`, else `PATH`.
- **Default reasons**: checks `default:` rows in the frozen plan's Source column via `plan-review/scripts/default_reasons.py`; missing or <3-word reasons are `info`.
- **Claims (`<!-- claims`)**: checks each `value | file column [row]` line in `<NAME>.md`, `Outputs:` Markdown files, or `--claims <path>` docs (`rows` gives data-row count; JSON takes dotted paths; `<`, `>`, `<=`, `>=`, and `%` supported). Rounded half-up/half-even match passes; truncated matches are `verified-truncated` (`info`); contradictions or explore-written outputs block; missing targets or unparsed lines are gaps.
- **Citations**: checks DOIs, `PMID: <n>`, `arXiv: <id>` in checked docs. Offline is `not checked (offline)` (gap). `--resolve-citations [--contact <email>]` queries Crossref, NCBI E-utilities, and arXiv and compares returned title + first author (`resolved`, `mismatch` [block], `unresolved` [block], `not checked (request failed)` [gap]).
- **Decisions (`logs/decisions.tsv`)**: checks rows at or after plan approval. Empty/unknown `plan_row` blocks (unplanned impactful choice); missing log when plan has `user`/`inherited:` rows is a gap.
- **Knobs (`UPPER_SNAKE`)**: lists top-level all-caps constants in planned scripts not named by any Choice cell (`info`); `knobs SCRIPT ...` prints them read-only without a gate.
- **Explain (`<!-- explain -->`)**: checks `number | factor | figure path` lines; cited figure must be an image/PDF in the repo written by a matched run (`figure found`); explore figures block.

## Validation, Plan evidence, Recovery, Qualification

- **`## Validation`**: when `<!-- validation-bindings -->` is declared, checks evidence file creation, pinned tests, and exit/status (`passed`, `failed` [block], `not run`/`changed`/`unattributable`/`unsupported` [gap]).
- **`## Plan evidence`**: re-runs `<!-- plan-evidence -->` commands via a strict read-only allowlist (10s each, 60s total): `still true`, `changed` (gap), or `not checked` (gap).
- **`## Recovery`**: lists multi-attempt steps; failed + equivalent retry is `info`; changed command/script/config is a gap (`equivalence not established`).
- **Re-pins & Instances**: `report` checks the newest approval instance by default (`--instance <id>` selects earlier); re-pinned scripts edited and run without `freeze <hash>` are gaps.
- **Qualification & Budgets**: Scope block includes **Qualification** (`qualified` or `not qualified` table), `Not recorded: environment`, `Tried before`, and `--hash-mb` (default 2000) / `--seconds` (default 120). `report --require-reportable` exits 3 when not qualified.

## Stale sweep

```bash
<skill-dir>/../../hooks/ll verify stale [--content] [--json]
```

Sweeps committed `provenance/receipts-<hash>.jsonl` and `outputs-<hash>.tsv` via git (no gate needed) and lists edited/deleted scripts, changed inputs, and rewritten/deleted outputs. By default uses size+mtime (`Not content-checked`); `--content` hashes against saved SHA256. In Mycelium projects, run printed `findings:` queries to spot at-risk findings in `.living/findings/`.

## Files a correction affects (`refs`), Overview (`status`), and `explore`

- **`refs <path> [--sha SHA256] [--json]`**: finds saved plans pinning `<path>` (`definite` if SHA256 matches `validation-<hash>.json`, `possible` otherwise). Read-only.
- **`status [--json]`**: one row per approved/verified plan with analysis folder, run count, `PROVENANCE.md` status, staleness, `Reportable` qualification, lint summary, and `ANALYSIS_MANIFEST.md` status.
- **`explore [--session ID | --all] [--json]`**: lists explore runs for promotion via `grill`; explores never validate checks or own outputs.

## Plan diff, Multiplicity, Runs, and Disclosure draft

- **`diff <old-hash> <new-hash>`**: compares two approved/pending plans row-by-row, flagging changed objectives, Choice cells, Inputs/Outputs, and bindings.
- **`multiplicity <hash> [--json]`**: chronological timeline of earlier plan revisions and explore runs touching the plan's scripts or outputs.
- **`runs [RESULTS_DIR] [--json]`**: lists step folders (`outputs/NN_name/`) or legacy `run_<YYYYMMDD>_<slug>` folders with `RUN.txt` labels and cross-analysis symlinks.
- **`disclose <hash> [--analysis-dir DIR]`**: drafts a plain-text AI-use methods summary citing `[source: ...]` or `[BLANK: ...]` for missing records.
