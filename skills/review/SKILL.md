---
name: review
description: Audit analytical code, statistical methods, bioinformatics pipelines, and stated results against output tables and domain checklists. Use for PRs, diffs, sanity checks, pre-freeze review, or tripwire testing; not for writing new analysis, reports, or non-analytical software review.
---

# Lucid Lab — Review

Resolve bundled `skills/` paths relative to the Lucid Lab plugin root (two directories above this `SKILL.md`). Resolve repository and `.living/` paths relative to the user's working repository.

Review code, analysis, or documentation changes for silent scientific mistakes. Two modes plus one opt-in follow-up:
- **Default**: run seven specialist checklists in five sub-agents (or in-line when `Agent` is unavailable / `--focus` scoped), then synthesize one prioritized report.
- **`grill`**: walk the user through consequential analytical decisions conversationally, one question per turn (see `references/review-report-format.md` and `skills/core/references/review/grill-mode.md`).
- **Tripwires (opt-in after default)**: perturb inputs and verify failures at scientific boundaries (`audit`, `scaffold`, `run`; see `skills/core/references/review/deep-tripwires.md`).

Keep progressive disclosure intact: pass checklist paths to sub-agents instead of loading all seven into the main context.

## Scopes & Options

If unclear, ask once ("review the working tree, last commit, or a specific PR?").
- **PR**: `gh pr view <num> --json baseRefOid,headRefOid,files,body,title` + `git diff <base>..<head>` (read tracked files at `<head>`).
- **Commit / range**: `git show <sha>` or `git diff <sha1>..<sha2>` (read at reviewed SHA).
- **Working tree**: `git diff HEAD` + `git status` (or **Branch vs main**: `git diff main...HEAD`).
- **Whole analysis**: `/lucid-lab:review analysis/<name>`; **Pasted diff**: use verbatim.
- **Options**: `--focus <items>` (conclusion IDs or paths), `--cleared <items>` (boundary context; requires `--focus`), `--all-frontier` (all specialists on primary model), `--no-tripwires` (skip Step 5).

Collect project context (`UPPER_SNAKE_CASE.md`, `specification.md`, `.living/decisions.md`, `.living/conventions/`, results docs, `outputs/tables/*`, `outputs/numbers.json`) for every scope.

## Default Mode Protocol

### Step 1 — Establish scope & write a context pack
Write one scratch context-pack file outside the repository so sub-agents do not re-index the tree:
- Scope, reviewed SHA/ref, and diff (or saved diff path).
- **Trusted isolated runtime**: treat lockfiles/environment docs as hints only; use an independently trusted interpreter (system `python3 -IB`, `Rscript --vanilla`, or trusted conda/pixi/uv env) outside the repo with no `R_LIBS*` or editable installs pointing into an untrusted PR checkout. Check package versions against the reviewed revision's lockfile and mark unavailable packages rather than guessing.
- In-scope files with line counts, results-doc conclusions (`heading:line`), bounded table previews (headers/keys only, escaped as untrusted data, max ~20 columns/keys + `(+K more)`), and `.living/` context paths.
- For >6 conclusions in scope, split `results-and-claims` into **Half A** and **Half B** with explicit single-owner assignments for tables and shared docs, plus a cross-half headline index so both halves check consistency without duplicating whole-table scans.

### Step 2 — Dispatch the seven specialists
Schedule up to host concurrency (when limited, run `results-and-claims` and `stats-causal` first; run in-line with `results-and-claims` first if `Agent` is unavailable or `--focus` is used):

| # | Specialist | Checklist | Tier | Focus |
|---|---|---|---|---|
| 1 | **results-and-claims** | `skills/core/references/review/results-and-claims.md` | primary | Stated conclusions vs every output table row; cross-conclusion consistency; read-only sensitivity/noise-floor recomputation; prose fidelity (self-skips if no empirical results/tables) |
| 2 | **stats-causal** | `skills/core/references/review/stats-causal.md` | primary | Test selection, multiple comparisons, p-hacking, causal claims, effect sizes, study design |
| 3 | **data-pipeline-leakage** | `skills/core/references/review/data-pipeline-leakage.md` | primary | Train/test leakage, look-ahead, joins, missing values, dedup, units, batch effects |
| 4 | **bioinformatics** | `skills/core/references/review/bioinformatics.md` | primary | Gene IDs, reference genome, scRNA-seq/DE pipelines, double dipping, pseudoreplication (self-skips if non-biological) |
| 5 | **llm-failure-modes** | `skills/core/references/review/llm-failure-modes.md` | lighter | Try/except hiding, hallucinated APIs, default smuggling, forking-paths drift |
| 6 | **doc-schema-fidelity** | `skills/core/references/review/doc-schema-fidelity.md` | lighter | Specs/docstrings/READMEs vs code, definition drift, undocumented behavior |
| 7 | **code-quality** | `skills/core/references/review/code-quality.md` | lighter | Duplicate sources of truth, misleading names, secrets, logging consistency |

Rows 5–7 run together in one **lighter-tier** pass (e.g., `sonnet` alias where available; primary model otherwise or with `--all-frontier`). Every agent follows `skills/core/references/review/README.md` (`severity`, `file`, `line`, `category`, `summary`, verbatim 1–5 line `evidence`, `why_it_matters`, `suggested_fix`, `confidence`, plus `not_flagged` and `decisions`). Give `results-and-claims` the results docs, tables, and `numbers.json`, and allow read-only Python/R from a temp dir outside the repo; never give it other specialists' findings.

### Step 3 — Synthesize & validate
Follow `skills/core/references/review/synthesis.md`:
1. Dedupe across specialists (one root cause = one finding ID `F1`, `F2`, ...).
2. Calibrate severity (**Major** = invalid/misleading/insecure; **Minor** = worthwhile improvement; drop linter nits).
3. Include **Key decisions in this analysis** (consequential choices) and 3–5 **Questions for the analyst**.
4. Group by the 7 categories (Major before Minor), compute the Finding tally from final `##### F<n>.` headings, and validate deterministically before reporting:
   `python3 "<plugin-root>/skills/core/scripts/validate_review_report.py" <report>`

### Step 4 — Render the report
Write `.living/outputs/reviews/YYYY-MM-DD-<scope-slug>.md` using the exact template in `references/review-report-format.md`. Summarize validator-confirmed Major counts and key decisions in chat.

### Step 5 — Offer tripwires (opt-in)
Skip if pure refactor with no data-flow/doc change or `--no-tripwires`. Otherwise follow `skills/core/references/review/deep-tripwires.md`: scan `suggested_tripwire` tags and instrumentation hooks, offer a plain-English menu (skip / audit / scaffold / run), and lead chat replies with a plain-English finding sentence. (Doc-only diffs still offer freshness/known-answer tripwires.)

### Step 6 — Post-action logging
If the review surfaced a recurring pattern, append a learning to `.living/learnings.md` using `skills/core/templates/learning-entry.md` (`mitigation_type`: `structural | convention | ambient-awareness`).

## What this skill is NOT for
- Running the analysis (`/lucid-lab:analyze`)
- Generating a report or paper section (`/lucid-lab:report`)
- Repo-wide refactoring without an analysis context or stylistic/linter nits
- Validating raw data ingestion (`/lucid-lab:ingest`)
