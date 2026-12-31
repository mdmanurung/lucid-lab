---
name: review
description: Audit analytical code, statistical methods, bioinformatics pipelines, and stated results against output tables and domain checklists. Use for PRs, diffs, sanity checks, pre-freeze review, or tripwire testing; not for writing new analysis, reports, or non-analytical software review.
---

# Lucid Lab — Review

Resolve bundled `skills/` paths relative to the Lucid Lab plugin root (two directories above this `SKILL.md`). Resolve repository and `.living/` paths relative to the user's working repository.

Audit code, analysis, or documentation changes for silent scientific mistakes. Keep progressive disclosure intact: pass checklist paths to sub-agents instead of loading all seven into the main context.
- **Default**: build a read-only context pack, run seven specialist checklists across five sub-agents (or in-line when `Agent` is unavailable / `--focus` scoped), and synthesize one validated report.
- **Tripwires (opt-in after default)**: perturb inputs and verify failures at scientific boundaries (`audit`, `scaffold`, `run`; see `skills/core/references/review/deep-tripwires.md`).
- **Pre-run conversational planning**: use `/lucid-lab:grill` (not a separate review mode).

## Scopes & Options

If unclear, ask once ("review the working tree, last commit, or a specific PR?").
- **PR**: `gh pr view <num> --json baseRefOid,headRefOid,files,body,title` + `git diff <base>..<head>` (read tracked files at `<head>`).
- **Commit / range**: `git show <sha>` or `git diff <sha1>..<sha2>` (read at reviewed SHA).
- **Working tree / branch**: `git diff HEAD` + `git status` (or `git diff main...HEAD`).
- **Whole analysis**: `/lucid-lab:review analysis/<name>`; **Pasted diff**: use verbatim.
- **Options**: `--focus <items>` (conclusion IDs or paths), `--cleared <items>` (boundary context; requires `--focus`), `--all-frontier` (all specialists on primary model), `--no-tripwires` (skip Step 5).

Collect project context (`UPPER_SNAKE_CASE.md`, `specification.md`, `.living/decisions.md`, `logs/decisions.tsv` — noting unpromoted `explore:*`, `drift:*`, and `improvised:*` rows — `.living/conventions/`, results docs, `outputs/tables/*`, `outputs/numbers.json`) for every scope.

For R/Python packages or reusable tools (`DESCRIPTION`, `pyproject.toml`), also audit against [package-lifecycle.md](../iterate/references/package-lifecycle.md) (`10.1371/journal.pcbi.1015015`): buried cohort defaults and parameter sensitivity (Tips 3, 8), crash-only or tautological AI tests (Tip 6), official-registry dependencies/licenses/citations (Tip 8), user-doc operational boundaries and release status (`experimental | maintained | deprecated`, Tips 7, 10), treating multi-agent findings as leads for human verification (Tip 9).

## Protocol

Read [references/dispatch-and-scoping.md](references/dispatch-and-scoping.md) for full Step 1–2 context-pack, Half A/B partition, model-tier, and `--focus` scoping rules.

### Step 1 — Establish scope & build context pack

Confirm scope (ask once if ambiguous) and write one scratch **context pack** in a temporary directory outside the repository listing: scope/SHA/diff, a locally provisioned trusted read-only runtime (`python3 -IB` / `Rscript --vanilla`, never untrusted checkout binaries) with lockfile version comparison, in-scope file line counts, results conclusion IDs, bounded ~400-char untrusted schema previews for tables/JSON registries, project context (including `logs/decisions.tsv`), and any `--focus`/`--cleared` or Half A/B partition.

### Step 2 — Dispatch specialists respecting host capacity

Run seven checklists (`results-and-claims`, `stats-causal`, `data-pipeline-leakage`, `bioinformatics`, plus one lighter pass combining `llm-failure-modes`, `doc-schema-fidelity`, and `code-quality` — split into three only with `--all-frontier` or software-only diffs) in five sub-agents using `skills/core/references/review/README.md` (`severity`, `file`, `line`, `category`, `summary`, `evidence`, `why_it_matters`, `suggested_fix`, `confidence`, `not_flagged`, `decisions`).

- **Waves & capacity:** schedule sub-agents respecting host capacity in waves (do not assume five concurrent slots; put `results-and-claims` and `stats-causal` in Wave 1). If dispatch reports `agent thread limit reached`, wait for an active specialist to finish and retry once; if capacity remains unavailable, run that checklist in-line.
- **Independence & in-line fallback:** keep `results-and-claims` independent of code-level findings (and split into Half A / Half B when >6 conclusions exist). Run checklists in-line only when `Agent` is unavailable or in a `--focus` scoped review, executing `results-and-claims` first before reading other checklists.
- **Model tiers & cross-vendor judge:** run primary specialists and synthesis on the session model; run the three mechanical checklists on the lighter `model_tier` from `.lucid-lab/models.json` when supported (never hardcode vendor/versioned IDs). When `.lucid-lab/harness.json` sets `require_cross_vendor_judge`, dispatch judge/review sub-agents on an explicit cross-vendor model different from `parent_model` (or run in-line on hosts without per-agent model selection). Record actual execution on the report's **Sub-agents run** line.

### Step 3 — Synthesize & validate

Follow `skills/core/references/review/synthesis.md`:
1. Dedupe across specialists (one root cause = one finding ID `F1`, `F2`, ...).
2. Calibrate severity (**Major** = invalid/misleading/insecure; **Minor** = worthwhile improvement; drop linter nits).
3. Include **Key decisions in this analysis** (consequential choices) and 3–5 **Questions for the analyst**.
4. Group by the 7 categories (Major before Minor, keeping `0 | 0 | 0` rows for self-skipped specialists), compute the Finding tally from final `##### F<n>.` headings, and validate deterministically before reporting:
   `<skill-dir>/../../hooks/llpy <skill-dir>/../core/scripts/validate_review_report.py <report>`

### Step 4 — Render the report

Write `.living/outputs/reviews/YYYY-MM-DD-<scope-slug>.md` using [references/review-report-format.md](references/review-report-format.md). Summarize validator-confirmed Major counts and key decisions in chat.

### Step 5 — Offer tripwires (opt-in)

Skip if pure refactor with no data-flow/doc change or `--no-tripwires`. Otherwise follow `skills/core/references/review/deep-tripwires.md`: scan `suggested_tripwire` tags and instrumentation hooks, offer a plain-English menu (skip / audit / scaffold / run), and lead chat replies with a plain-English finding sentence.

### Step 6 — Post-action logging

If the review surfaced a recurring pattern, append a learning to `.living/learnings.md` using `skills/core/templates/learning-entry.md` (`mitigation_type`: `structural | convention | ambient-awareness`). Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.

## What this skill is NOT for

- Running the analysis (`/lucid-lab:analyze`)
- Interactive pre-run planning (`/lucid-lab:grill`)
- Generating a report or paper section (`/lucid-lab:report`)
- Validating raw data ingestion (`/lucid-lab:core ingest`)
- Repo-wide refactoring without an analysis context or stylistic/linter nits
