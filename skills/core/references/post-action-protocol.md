# Post-Action Hook Protocol, Verification & Troubleshooting

`<skill-dir>` is the folder that holds the core skill's `SKILL.md`.

Execute after **any** significant action (analysis step, data ingestion, algorithm implementation, report generation) in a `.living/` repository.

The session log named by the post-action hook (`.living/log/<date>-<nnn>-<project>.md`) is hook-owned and append-only: append to it; never rewrite it (Stop needs its header).

## Post-Action Steps
1. **Update manifests**: Update `ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, etc.
2. **Update documentation**: Update or create the `UPPER_SNAKE_CASE.md` file in the affected subfolder with current status, key findings, and open questions.
3. **Log decisions**: Append non-obvious choices to `.living/decisions.md` using `skills/core/templates/decision-log-entry.md`. Set `**Status**:` and cite replaced entries in `**Supersedes**:` by date and exact heading title (never edit an earlier entry).
4. **Log learnings**: Append unexpected gotchas/failures to `.living/learnings.md` using `skills/core/templates/learning-entry.md`. Derive `mitigation_type` (`structural | convention | ambient-awareness`) and fill `structural_mitigation_candidate`. Promote transferable insights to `~/.mycelium/knowledge/{domain}.md` (`status: unreviewed`). Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.
5. **Log todos**: Create `todo/[item].md` and mutate `todo/TODO_REGISTRY.md` only via `skills/core/scripts/upsert_table_row.py`.
6. **Validate**: Run `skills/core/scripts/validate_structure.py`.
7. **Crystallize conventions**: Check `.living/learnings.md` for 3+ related entries; add or refine `.living/conventions.md` with `Source:` citations and update `mitigation_type`.
8. **Update `LOG_REGISTRY.md`**: Run `skills/core/scripts/upsert_registry_row.py` using the exact Session ID from the active session log (`session_id:` field).
9. **Convention feedback**: Note helpfulness or gaps in active convention packs.
10. **Write session summary**: Update the hook-supplied handoff path (`.mycelium/run/<host>/<session-id>/last-session.md` or `.mycelium/last-session.md`) with **exactly** these five `##` headings in order (at least one bullet per section):

```markdown
SESSION RESUME — Last session (YYYY-MM-DD HH:MM):

## What was worked on
- [Semantic summary of accomplishments]

## Key decisions made
- [Decision]: [rationale] (see .living/decisions.md)

### Locked decisions
- [Decision the next session must not reopen without new evidence or user agreement] ([decisions.md date and exact heading])

## Blockers & surprises
- [Resolved/Unresolved]: [what happened, resolution or status]

### Dead ends — do not redo
- [Approach tried and abandoned]: [why it failed, with evidence or path]

## Current state
- Branch: X | Tests: N passing | [environment notes]

## Next steps
- [Actionable items with specific commands]
```

Run `git log --since=<session-start-timestamp>` and `git diff --stat` so the summary covers the full session cumulatively.

## Automated Enforcement (Claude Code & Codex Hooks)
- `skills/core/hooks/mycelium-health.sh` (`SessionStart`): loads handoff, snapshots dirty baseline, triggers knowledge audit if `.last-audit` is >24h old.
- `skills/core/hooks/mycelium-post-action.sh` (`PostToolUse` shell): detects Python/R/Jupyter/pipeline runs and emits the debounced post-action directive.
- `skills/core/hooks/mycelium-stop-check.sh` (`Stop`): extracts data lineage synchronously, blocks if `.living/` was not updated after significant work, and checks the 5-section handoff summary.

## Subagent-Driven Sessions
1. Subagents focus on implementation and report back.
2. After subagent batches finish, dispatch a crystallization pass to update `.living/{learnings,decisions}.md`, write the 5-section handoff summary, and check cross-project relevance.

## Verification & Troubleshooting
- **Claude hooks**: `cat .claude/settings.local.json` (SessionStart, PreToolUse, PostToolUse, PostToolUseFailure, Stop).
- **Codex hooks**: inspect `hooks/codex.json` and check `trustStatus` in Codex app Settings -> Hooks.
- **Knowledge index**: `grep "BEGIN KNOWLEDGE SUMMARY" .living/INDEX.md` or run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/generate_index.py --living-dir .living/ --summary-heuristic --dry-run`.
- **Recall**: `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/recall_lessons.py --living-dir .living/ --tag <known-tag>`.
- **Repair**: run `<skill-dir>/../../hooks/ll migrate --repo .` or `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/migrate_existing_repos.py --repo .`.
