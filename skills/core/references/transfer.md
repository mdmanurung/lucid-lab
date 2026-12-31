# Knowledge Transfer (`/lucid-lab:core transfer`)

User-invoked mode (`/lucid-lab:core transfer`, or `$lucid-lab:core transfer` on Codex). Resolve bundled `skills/` paths relative to the Lucid Lab plugin root (two directories above `skills/core/SKILL.md`), and resolve project and `.living/` paths relative to the repositories being scanned.

Scan recent learnings across sibling subprojects, identify actionable cross-pollination opportunities, and **propose** them in an audit report. Write to another project's `.living/learnings.md` only after the user confirms. Run the scan as a background subagent rather than in the main context. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.

Run only in a meta-project, or a project nested in one, with two or more sibling projects that have `.living/`, one or two levels below it. Otherwise say so and stop.

**Total runtime target: <2 minutes.**

## Steps

1. **Inventory projects.** Find all `.living/learnings.md` files under the meta-project root (`find {meta-project-root} -path "*/.living/learnings.md" -not -path "*/node_modules/*"`). Walk up from the current repo to the nearest parent containing `.living/` (or use the current directory if it is the meta-project). Treat the meta-project's own `.living/learnings.md` separately as the baseline of already-transferred knowledge.
2. **Read recent learnings (context-efficient).** Read each subproject's `.living/INDEX.md` first, then run `tail -80 {subproject}/.living/learnings.md` and `tail -100 {meta-project}/.living/learnings.md` — **never read full `learnings.md` files** (some exceed 300KB).
3. **Cross-reference for transfer opportunities.** Keep only concrete, actionable transfers not already in the meta-project baseline: debugging patterns preventing similar bugs, shared dependency/API insights, transferable workflow improvements, or relevant scientific methodology lessons. Skip project-specific trivia, duplicates (check target with `tail -30`), and abstract similarities with no actionable outcome.
4. **Draft transfers (write nothing to `learnings.md` yet).** Draft each entry for the target project (and the meta-project aggregate if not already present) using the format below. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`. Format:

```markdown
### [YYYY-MM-DD] [Short Learning Title]

**Category**: [gotcha|edge-case|insight|failure|tip]

**What happened**: [Adapted for the target project's context, 1–2 sentences]

**Why it matters**: [Why this applies to the target project specifically]

**Resolution**: [Concrete fix or pattern to apply]

**Tags**: [relevant, tags, for, searchability]

**mitigation_type**: [structural|convention|ambient-awareness — derived in the target]

**structural_mitigation_candidate**: [Concrete test or check adapted to the target project]

source: [source project name] (auto-transferred by mycelium)
```

5. **Generate audit report.** Create `{meta-project}/.living/outputs/knowledge-transfers/` if absent and write `YYYY-MM-DD.md` using `skills/core/templates/knowledge-transfer-report.md` (max 50 lines unless findings are exceptional; write a brief "all clear" report if none found). Mark every drafted transfer `PROPOSED`.
6. **Confirm, then apply.** Show the user each proposed transfer and its target file, and ask which to apply. Wait for the answer. A background subagent returns proposals to the main agent, which asks. Append only confirmed entries via `printf >> file` (never read the full target `learnings.md` before appending), then mark them `APPLIED` in the report. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`. With no answer, leave them `PROPOSED`.
7. **Update timestamp.** Record completion: `date -u +"%Y-%m-%dT%H:%M:%SZ" > {meta-project}/.living/outputs/knowledge-transfers/.last-run`.

## Transfer Rules & Constraints

- **Derive `mitigation_type` in the target project:** Apply the classification rule in `skills/core/templates/learning-entry.md` (`structural` when a shipped check enforces it in the target codebase, `convention` when the target's `.living/conventions.md` covers it, else `ambient-awareness`). Always inspect the **target** project's code, tests, and `.living/conventions.md` — a check shipped in the source project does not protect the target. Apply the same target-side derivation when drafting the meta-project aggregate entry.
- **Adapt, do not copy-paste:** Rewrite entries for the target project's context, 1–2 sentences per field, preserving every field above including both mitigation fields and `source: ... (auto-transferred by mycelium)`.
- **Strict write gate:** Never append to any `learnings.md` without explicit user confirmation; keep total runtime under 2 minutes and always use `tail -80` / `tail -30` + `printf >> file`. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.
- **When offered:** `mycelium-health.sh` notes when >24h have elapsed since `.last-run`; ask the user before running a scan, or run manually via `/lucid-lab:core transfer`.
