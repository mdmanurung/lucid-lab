# review

Audits analytical code, statistical methods, bioinformatics pipelines, and stated results against output tables and seven domain checklists. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT). Guide: [Full analysis workflow](../../guides/full-workflow.md).

## Synopsis

Invoke with `/lucid-lab:review [scope] [options]` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:review [scope] [options]` (Codex).

| Option / Mode | Meaning |
|---|---|
| Default (PR, commit, working tree, `analysis/<name>`) | Builds a read-only context pack, runs seven specialist checklists across subagents, and synthesizes one prioritized report. |
| `grill` | Walks you through consequential analytical decisions conversationally, one question per turn. |
| `--focus <items>` | Scopes the review to specific conclusion IDs or paths. |
| `--cleared <items>` | Boundary context for `--focus` runs. |
| `--all-frontier` | Runs all specialists on the primary model. |
| `--no-tripwires` | Skips opt-in input-perturbation tripwire checks at the end. |

## Reads

Target diff or `analysis/<name>/` directory, `UPPER_SNAKE_CASE.md`, `.living/decisions.md`, `.living/conventions/`, `.living/claims.json`, `outputs/tables/*`, `outputs/numbers.json`, and environment lockfiles (`pyproject.toml`, `renv.lock`, `uv.lock`) using an isolated read-only runtime.

## Writes

| What | Where | When |
|---|---|---|
| Context pack | Temporary directory outside the repository | Step 1 of every review |
| Review report & claim bindings | `.living/outputs/reviews/` and `.living/claims.json` (via `claim_ledger.py ingest-review`) | When reviewing a living repository |

## Confirmation

| Step | Kind |
|---|---|
| Asking scope if ambiguous (working tree, commit, or PR) | The agent's instruction |
| Running opt-in tripwire perturbations | The agent's instruction |

## Notes

- `review` judges methods, code, and interpretation; [verify](verify.md) checks only whether the execution record matches the approved plan. Run `review` before `freeze <hash>` for reportable work.
- When reviewing R/Python packages or reusable tools, pair the checklists with [Develop a package](../../guides/develop-a-package.md) (buried defaults, AI test quality, dependencies/citations, operational boundaries, release status).
- For automated `@codex` pull-request review comments, use [codex-review](codex-review.md).
