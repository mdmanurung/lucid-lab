---
name: core
description: Initialize and maintain the .living project memory layer for decisions, learnings, findings, conventions, and data lineage. Use to set up .living, crystallize learnings or findings, install conventions, or manage project memory; not for report writing, generic refactoring, or git setup.
---

# Lucid Lab — Living Repository Core

## Bundled paths

Resolve paths beginning with `skills/` or `network/` relative to the Lucid Lab plugin root—the ancestor containing `.codex-plugin/` and `.claude-plugin/`—not relative to the user's working repository. Keep `.living/`, `.mycelium/`, and project manifest paths relative to the user's repository.

Dedicated companion skills:
- `/lucid-lab:analyze` — start or continue an analysis
- `/lucid-lab:report` — generate a structured report
- `/lucid-lab:ideas` — park or triage `todo/` ideas and brainstorm
- `/lucid-lab:harden` — turn a learning's `structural_mitigation_candidate` into a test or run seam-TDD
- `/lucid-lab:review` — review code/analysis changes against scientific checklists

Consult `references/modes-detail.md` for full step-by-step protocols of each mode, `references/post-action-protocol.md` for the full Post-Action Hook Protocol, verification table, and troubleshooting, and [references/data-lineage.md](references/data-lineage.md) / [references/provenance-schema.json](references/provenance-schema.json) for execution data-lineage and provenance schemas. Consult [references/scientific-rigor.md](references/scientific-rigor.md) for the PLOS Computational Biology Scientific Rigor & Anti-Slop Operating Standard and [references/visualization-style.md](references/visualization-style.md) for plot-category rules (`PaCMAP`, `PCA`, `boxplots`, `violins`, `scatter`, `heatmaps`).

---

## Mode routing

| Mode | Trigger | Purpose & Key Command |
|---|---|---|
| `living-init` | "set up living repo", "initialize living repo", "restructure this repo" | Also answers to its old name `init`. Not the `init` skill (the approval gate). It writes hooks into `.claude/settings.local.json`, so say so and wait for a yes before running it. Scaffold `.living/`, manifests, `MYCELIUM.md`/`CLAUDE.md`/`AGENTS.md`, core convention pack (`robust-analysis`; `report-generator` is opt-in via `install-convention`), linters (`setup_linters.py`), workflow (`setup_workflow.py`), claim ledger (`claim_ledger.py init`), `todo/`, and `INDEX.md`. Run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/init_repo.py` and confirm with `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/validate_structure.py`. (Antigravity: follow `skills/core/references/antigravity-init.md`.) |
| `ingest` | "ingest dataset", "add data", "import data" | User-invoked (`/lucid-lab:core ingest`): register raw datasets with provenance, sample-ledger checks, and `DATA_MANIFEST.md` updates via [references/data-ingest-conventions.md](references/data-ingest-conventions.md). |
| `install-convention` | "install convention", "add bioinformatics conventions" | Copy a domain pack from `network/conventions/` into `.living/conventions/[name]/` and register it in `ACTIVE_CONVENTIONS.yaml` via `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/install_convention.py` (`skills/core/references/marketplace-guide.md`). |
| `crystallize` | "crystallize learnings", "review learnings" | Surface recurring patterns (3+ entries) via `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/detect_recurrence.py --living-dir .living/`, promote transferable patterns to `~/.mycelium/knowledge/{domain}.md` (`status: unreviewed`), and draft local conventions in `.living/generated-conventions/` (`skills/core/references/skill-generation-guide.md`). |
| `crystallize-findings` | "crystallize findings", "log findings" | Extract empirical findings from `.living/log/`, gate via `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/claim_ledger.py gate-crystallize <ids>`, write topic files in `.living/findings/`, upsert `FINDINGS_REGISTRY.md` via `upsert_table_row.py`, and rebuild `INDEX.md` with `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/crystallize_findings.py`. |
| `transfer` | "transfer knowledge", "cross-pollinate", "sync learnings" | User-invoked (`/lucid-lab:core transfer`, meta-project only with >=2 `.living/` siblings): run [references/transfer.md](references/transfer.md) as a background subagent, proposing transfers before writing. |
| `contribute` | "contribute convention", "share back" | Package `.living/generated-conventions/[name]/` into `.living/generated-conventions/[name]/pack/` in the user's repository with anonymized provenance. |
| `file-issue` | "file issue", "report convention gap" | Capture context and draft a structured convention-gap/improvement issue for review. |
| `recall` | "what do we know about X", "fetch entry L-42", "/recall" | Targeted lookup without whole-file reads: `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/recall_lessons.py --living-dir .living/ [--tag <t>] [--term '<text>'] [--follow] [--id L-42|D-7] [--since YYYY-MM-DD]`. Check `.living/INDEX.md` (`By tag`) first. |
| `decision-status` | "which decision is current", competing `.living/decisions.md` entries | Read-only here: say which entry binds by `skills/core/references/decision-status.md` sections 1 and 2. To record a resolution, ask the user to type `/lucid-lab:decision-status <topic>`; this mode appends nothing. |
| `migrate` | "migrate this repo", "upgrade mycelium" | `ll migrate` does the work and `../init/SKILL.md` section 7 documents it. Run `<skill-dir>/../../hooks/ll migrate --dry-run` and show the output. Run the write only when the user typed this mode or says yes to the dry run. |
| `todo-idea` | "todo idea", "add todo", "/todo-idea" | Follow the capture step of `../ideas/SKILL.md`. Do not write `todo/` another way. |
| `knowledge-init` | "knowledge init", "set up knowledge" | Run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/init_knowledge.py` and `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/generate_index.py` to initialize `~/.mycelium/knowledge/` and `MEMORY.md` routing tables. |

---

## Post-Action Hook Protocol (Summary)

Execute after **any** significant action (analysis step, data ingestion, algorithm implementation, report generation). Never rewrite the hook-owned `.living/log/<date>-<nnn>-<project>.md` file—append only so `Stop` retains its YAML frontmatter.

1. Update manifests (`ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, etc.) and the subfolder's `UPPER_SNAKE_CASE.md`.
2. Append non-obvious choices to `.living/decisions.md` (with `**Status**:` and `**Supersedes**:` by date + exact heading; never edit prior entries).
3. Append unexpected gotchas/failures to `.living/learnings.md` using `skills/core/templates/learning-entry.md` (`mitigation_type`: `structural | convention | ambient-awareness`, plus `structural_mitigation_candidate`). Promote transferable entries to `~/.mycelium/knowledge/{domain}.md`. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`. A candidate that has not shipped does not count; `$lucid-lab:harden` ships the test and then marks the entry `structural`.
4. Add `todo/` items via `upsert_table_row.py` and validate repo structure with `skills/core/scripts/validate_structure.py`.
5. Crystallize recurring patterns (3+ learnings) into `.living/conventions.md` with `Source:` citations.
6. Update `LOG_REGISTRY.md` via `skills/core/scripts/upsert_registry_row.py` using the active session log's exact `session_id:`.
7. Write the cumulative 5-section `SESSION RESUME` handoff to the hook-supplied path (`.mycelium/run/<host>/<session-id>/last-session.md` or `.mycelium/last-session.md`) using the exact `##` headings: `## What was worked on`, `## Key decisions made` (`### Locked decisions`), `## Blockers & surprises` (`### Dead ends — do not redo`), `## Current state`, `## Next steps`. Ground it in `git log --since=<session-start-ts>` and `git diff --stat`.

See `references/post-action-protocol.md` for full templates, hook mechanics (`mycelium-health.sh`, `mycelium-post-action.sh`, `mycelium-stop-check.sh`), subagent crystallization, verification checks, and troubleshooting.
