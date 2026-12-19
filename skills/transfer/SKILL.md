---
name: transfer
description: Cross-pollinate learnings across related projects by scanning .living/learnings.md entries and proposing actionable transfers. Use on "transfer knowledge", "cross-pollinate", or "sync learnings"; not for single-repo refactoring or new analysis.
---

# Lucid Lab: Knowledge Transfer

Resolve bundled `skills/` paths relative to the Mycelium plugin root (two
directories above this `SKILL.md`). Resolve project and `.living/` paths
relative to the repositories being scanned.

Scan recent learnings across all subprojects, identify actionable cross-pollination opportunities, and **propose** them in a report. Write to another project's `.living/learnings.md` only after the user confirms. The scan is designed to run AS a subagent (background task), not in the main context. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.

Run only in a meta-project, or a project nested in one, with two or more sibling projects that have `.living/`, one or two levels below it. Otherwise say so and stop.

**Total runtime target: <2 minutes.**

## Steps

### 1. Inventory projects

Glob for all `.living/learnings.md` files under the meta-project root:

```bash
find {meta-project-root} -path "*/.living/learnings.md" -not -path "*/node_modules/*"
```

The meta-project is found by walking up from the current repo to find the nearest parent directory that contains a `.living/` folder. If the current directory IS the meta-project (e.g., `Science/`), use it directly.

List all subproject learnings files found. The meta-project's own `.living/learnings.md` is the baseline of already-transferred knowledge — treat it separately.

### 2. Read recent learnings (context-efficient)

- Read each subproject's `.living/INDEX.md` first to understand project context and entry counts.
- Use `tail -80` via Bash on each subproject's `learnings.md` to get only recent entries — **NEVER read full files** (some are 300KB+).
- Read the meta-project's `.living/learnings.md` last 100 lines as the baseline of already-transferred knowledge.

```bash
# For each subproject:
tail -80 {subproject}/.living/learnings.md

# For meta-project baseline:
tail -100 {meta-project}/.living/learnings.md
```

### 3. Cross-reference for transfer opportunities

For each recent learning in each subproject, evaluate:

- Does this apply to any **other** subproject? (shared infrastructure, similar analysis patterns, common pitfalls)
- Is it **already** in the meta-project's cross-project learnings (baseline check)?
- Would transferring this **concretely prevent a future issue** or **improve a workflow**?

Focus ONLY on actionable transfers:
- Debugging patterns that prevent bugs in similar code
- API/infrastructure insights affecting shared dependencies
- Workflow patterns improving similar processes
- Scientific methodology insights relevant to related analyses

IGNORE:
- Project-specific implementation details with no generalizable lesson
- Learnings already transferred to the meta-project (present in baseline)
- Trivial or obvious connections without concrete benefit
- Theoretical similarities without an actionable outcome

### 4. Draft transfers

For each identified transfer, draft the entry for the target project's `.living/learnings.md` using the learning entry template format. Write nothing to any `learnings.md` at this step. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`. Judge enforcement in the target project (see the rules below):

```markdown
### [YYYY-MM-DD] [Short Learning Title]

**Category**: [gotcha|edge-case|insight|failure|tip]

**What happened**: [Adapted description — rewritten for the target project's context, not copy-pasted verbatim from source]

**Why it matters**: [Why this is relevant to THIS project specifically]

**Resolution**: [The fix or pattern to apply]

**Tags**: [relevant, tags, for, searchability]

**mitigation_type**: [structural|convention|ambient-awareness — derived in the target, see below]

**structural_mitigation_candidate**: [The concrete test or check that would catch this in the target project, adapted from the source's]

source: [source project name] (auto-transferred by mycelium)
```

**Transfer rules**:
- Rewrite the learning for the target project's context — don't dump the source project's jargon
- Keep each field to one or two sentences; the entry still carries every field above, including both mitigation fields and `source:`
- Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`. Judge enforcement in the **target** project, never the source: search the target's code (not only its tests) for a shipped check of any of those kinds, and read the target's own `.living/conventions.md`. A check the source shipped does not protect the target.
- The `source:` field with `(auto-transferred by mycelium)` tag makes transfers auditable and distinguishable from manual entries
- Also draft each transfer for the meta-project's `.living/learnings.md` if not already present there (the cross-project aggregate), judging enforcement in the meta-project the same way. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.
- After confirmation, use `printf >> file` to append — do NOT read the full target file first

### 5. Generate report

Write an audit report to:
```
{meta-project}/.living/outputs/knowledge-transfers/YYYY-MM-DD.md
```

Use the template at `skills/core/templates/knowledge-transfer-report.md`.

If the output directory does not exist, create it:
```bash
mkdir -p {meta-project}/.living/outputs/knowledge-transfers/
```

The report serves as an **audit trail** of what was proposed and why. It holds each drafted entry and its target file.

Report constraints:
- **Max 50 lines** unless there are exceptional findings
- If no transfers are found, write a brief "all clear" report — this is expected most days
- Mark each transfer as `PROPOSED` in the report

### 6. Confirm, then apply

Show the user each proposed transfer and its target file, and ask which to apply. Wait for the answer. A background subagent returns the proposals to the main agent, which asks. Append only the confirmed entries, then mark them `APPLIED` in the report. With no answer, leave them `PROPOSED`.

### 7. Update timestamp

```bash
date -u +"%Y-%m-%dT%H:%M:%SZ" > {meta-project}/.living/outputs/knowledge-transfers/.last-run
```

## Constraints

- Total runtime target: <2 minutes
- NEVER read full learnings files — always use `tail -80`
- Never append to a `learnings.md` without the user's confirmation. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.
- Use `printf >> file` to append confirmed entries — never read the target's learnings file before writing (reading its `.living/conventions.md` and grepping its tests to derive `mitigation_type` is expected)
- Keep transferred entries concise: one or two sentences per field, with every field of the entry format above
- The `(auto-transferred by mycelium)` tag in the source field makes transfers auditable
- If a transfer would be a near-duplicate of an existing recent entry in the target (check with `tail -30`), skip it

## When this runs

- **Offered at session start (scan and report only)**: when >24h since the last run, `mycelium-health.sh` (checking `.last-run`) says a transfer is due. Ask the user before running it.
- **Manual**: User invokes `/lucid-lab:transfer` or says "transfer knowledge", "cross-pollinate", "sync learnings", or "knowledge transfer"
