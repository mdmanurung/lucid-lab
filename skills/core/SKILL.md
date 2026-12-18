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
- `/lucid-lab:transfer` — cross-pollinate learnings across sibling projects
- `/lucid-lab:harden` — turn a learning's `structural_mitigation_candidate` into a test
- `/lucid-lab:review` — review code/analysis changes against scientific checklists
- `/lucid-lab:codex-review` — respond to Codex PR review comments

Consult `references/modes-detail.md` for full step-by-step protocols of each mode and `references/post-action-protocol.md` for the full Post-Action Hook Protocol, verification table, and troubleshooting.

---

## Mode routing

| Mode | Trigger | Purpose & Key Command |
|---|---|---|
| `init` | "set up living repo", "initialize living repo", "restructure this repo" | Scaffold `.living/`, manifests, `MYCELIUM.md`/`CLAUDE.md`/`AGENTS.md`, core convention packs (`robust-analysis`, `report-generator`, `idea-generator`), linters (`setup_linters.py`), workflow (`setup_workflow.py`), claim ledger (`claim_ledger.py init`), `todo/`, and `INDEX.md`. Run `python3 skills/core/scripts/init_repo.py` and confirm with `python3 skills/core/scripts/validate_structure.py`. (Antigravity: follow `skills/core/references/antigravity-init.md`.) |
| `ingest` | "ingest dataset", "add data", "import data" | Place raw data in `data/raw/[name]/`, generate metadata from `skills/core/templates/{schema.yaml,provenance.md,summary_stats.md}`, update `data/DATA_MANIFEST.md`, log decisions, and run post-action protocol (`skills/core/references/data-ingest-conventions.md`). |
| `install-convention` | "install convention", "add bioinformatics conventions" | Copy a domain pack from `network/conventions/` into `.living/conventions/[name]/` and register it in `ACTIVE_CONVENTIONS.yaml` via `python3 skills/core/scripts/install_convention.py` (`skills/core/references/marketplace-guide.md`). |
| `crystallize` | "crystallize learnings", "review learnings" | Surface recurring patterns (3+ entries) via `python3 skills/core/scripts/detect_recurrence.py --living-dir .living/`, promote transferable patterns to `~/.mycelium/knowledge/{domain}.md` (`status: unreviewed`), and draft local conventions in `.living/generated-conventions/` (`skills/core/references/skill-generation-guide.md`). |
| `crystallize-findings` | "crystallize findings", "log findings" | Extract empirical findings from `.living/log/`, gate via `python3 skills/core/scripts/claim_ledger.py gate-crystallize <ids>`, write topic files in `.living/findings/`, upsert `FINDINGS_REGISTRY.md` via `upsert_table_row.py`, and rebuild `INDEX.md` with `python3 skills/core/scripts/crystallize_findings.py`. |
| `transfer` | "transfer knowledge", "cross-pollinate", "sync learnings" | Meta-project only (>=2 `.living/` siblings): delegate to `../transfer/SKILL.md` as a background subagent. |
| `contribute` | "contribute convention", "share back" | Package `.living/generated-conventions/[name]/` into `network/community-contributed/[name]/` with anonymized provenance. |
| `file-issue` | "file issue", "report convention gap" | Capture context and draft a structured convention-gap/improvement issue for review. |
| `recall` | "what do we know about X", "fetch entry L-42", "/recall" | Targeted lookup without whole-file reads: `python3 skills/core/scripts/recall_lessons.py --living-dir .living/ [--tag <t>] [--term '<text>'] [--follow] [--id L-42|D-7] [--since YYYY-MM-DD]`. Check `.living/INDEX.md` (`By tag`) first. |
| `decision-status` | "which decision is current", competing `.living/decisions.md` entries | Resolve by `skills/core/references/decision-status.md` (explicit `**Supersedes**:`, scope, compatibility), ask user only about contested choices (max 3/session), and append a `Resolution:` entry. |
| `migrate` | "migrate this repo", "upgrade mycelium" | Run `hooks/ll migrate --dry-run` / `hooks/ll migrate --repo .` (or `python3 skills/core/scripts/migrate_existing_repos.py --repo .` for `.living/`-only updates). |
| `todo-idea` | "todo idea", "add todo", "/todo-idea" | Create `todo/[slug].md` from `skills/core/templates/TODO_ITEM_TEMPLATE.md` and upsert `todo/TODO_REGISTRY.md` via `python3 skills/core/scripts/upsert_table_row.py todo/TODO_REGISTRY.md '<title>' '\| ... \|'`. |
| `knowledge-init` | "knowledge init", "set up knowledge" | Run `python3 skills/core/scripts/init_knowledge.py` and `python3 skills/core/scripts/generate_index.py` to initialize `~/.mycelium/knowledge/` and `MEMORY.md` routing tables. |

---

## Post-Action Hook Protocol (Summary)

Execute after **any** significant action (analysis step, data ingestion, algorithm implementation, report generation). Never rewrite the hook-owned `.living/log/<date>-<nnn>-<project>.md` file—append only so `Stop` retains its YAML frontmatter.

1. Update manifests (`ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, etc.) and the subfolder's `UPPER_SNAKE_CASE.md`.
2. Append non-obvious choices to `.living/decisions.md` (with `**Status**:` and `**Supersedes**:` by date + exact heading; never edit prior entries).
3. Append unexpected gotchas/failures to `.living/learnings.md` using `skills/core/templates/learning-entry.md` (`mitigation_type`: `structural | convention | ambient-awareness`, plus `structural_mitigation_candidate`). Promote transferable entries to `~/.mycelium/knowledge/{domain}.md`.
4. Add `todo/` items via `upsert_table_row.py` and validate repo structure with `skills/core/scripts/validate_structure.py`.
5. Crystallize recurring patterns (3+ learnings) into `.living/conventions.md` with `Source:` citations.
6. Update `LOG_REGISTRY.md` via `skills/core/scripts/upsert_registry_row.py` using the active session log's exact `session_id:`.
7. Write the cumulative 5-section `SESSION RESUME` handoff to the hook-supplied path (`.mycelium/run/<host>/<session-id>/last-session.md` or `.mycelium/last-session.md`) using the exact `##` headings: `## What was worked on`, `## Key decisions made` (`### Locked decisions`), `## Blockers & surprises` (`### Dead ends — do not redo`), `## Current state`, `## Next steps`. Ground it in `git log --since=<session-start-ts>` and `git diff --stat`.

See `references/post-action-protocol.md` for full templates, hook mechanics (`mycelium-health.sh`, `mycelium-post-action.sh`, `mycelium-stop-check.sh`), subagent crystallization, verification checks, and troubleshooting.
