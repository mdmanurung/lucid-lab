---
name: decision-status
disable-model-invocation: true
description: Resolve contested .living/decisions.md threads, maintain GLOSSARY.md/ITERATIONS.md, or write a sourced pre-plan research note. Not for logging new decisions unprompted.
---

# Lucid Lab: Decision status

Settle which past decision binds the current task. Retrieve only the entries the task touches, resolve what the log itself settles, ask the user about the rest, and record the user's answer as a new entry. The newest entry never wins by recency alone. Adapted from Matt Pocock's grill-with-docs skill (MIT).

## 1. Retrieve the touched thread

- Requires `.living/decisions.md` or at least one `--decisions-tsv PATH` (`analysis/<name>/logs/decisions.tsv`). Without either, say so and stop.
- Name the decision points the task depends on (for example batch correction, the DE model, a cohort filter). For each, pick tags from `.living/INDEX.md` or the entries' `**Tags**:` lines, and plain terms for the method names. About half the entries in real logs carry no tags, so always pass terms as well.
- Run the parser beside this file, from stdin so Mycelium's hooks stay closed:

  ```bash
  <skill-dir>/../../hooks/llpy - --living-dir .living [--decisions-tsv analysis/<name>/logs/decisions.tsv] --tag <tag> --term '<regex>' < <skill-dir>/scripts/decision_threads.py
  ```

  `--tag`, `--term`, and `--decisions-tsv` repeat; `--include-learnings` also searches `learnings.md`; `--json` gives the raw records (`--decisions-tsv PATH` extracts non-`start` `drift:`, `improvised:`, and `explore:` rows from `logs/decisions.tsv` even when `.living/decisions.md` is absent). Running the script by path opens Mycelium's post-action cycle, so never do that. If the command fails (for example `llpy` finds no Python 3.12 or later), fall back to `rg -n '^#{2,3} .*<term>' .living/decisions.md` and read the entries directly.
- The output is extraction only. `status`, `supersedes`, `scope`, and `revisit` are raw field text (both `**Field**:` and `**Field:**` are read); `hints` are status words found in the heading. None of them is a verdict.
- Read the body of every listed entry that could bind the task before resolving anything. A heading word such as "held" may be qualified in the body.

## 2. Resolve by rule

Read `<skill-dir>/../core/references/decision-status.md`, "The fields" and section 2, and apply its rules. It holds the only copy. For each decision point, the first rule that fits wins: explicit supersession, scope match, compatible entries, contested.

An entry with no status is `unknown`, not `current`. You may say an entry looks superseded and why, but never treat it as demoted until the log or the user says so. Positional IDs (`D-143`, `L-42`) in headings are not stable; cite entries by date and exact heading title with the line number.

## 3. Ask only what is contested

- Ask only about a decision point the task touches that has two or more entries unresolved by rules 1–3, or where a premise named in an entry has changed (for example new data, or a `**Revisit when**:` condition that now holds).
- One question per message, most consequential first. Quote the competing entries by date, title, and line, say what each implies for the task, and recommend one.
- When called from grill, ask nothing here: return each contested point to grill, which asks it within its own five-question cap.
- Cap: **three questions per session**. Past the cap, carry each remaining contested point forward as `contested` with your recommended reading, and name it in the answer; do not quietly pick one.

## 4. Record the user's answer

The agent asks first because this skill says so; nothing enforces it unless `.lucid-lab/gate.json` sets `confirm_writes` to true. Then, before the append, run `<skill-dir>/../../hooks/llpy <skill-dir>/../../hooks/confirm_write.py prepare --kind decision-status --target .living/decisions.md`, show the user the `confirm write <id>` line it prints, and append only after they type it: the gate denies the write before.

Once the user explicitly confirms a resolution in the conversation, append one new entry to the end of `.living/decisions.md`. Never edit, reorder, renumber, or delete an existing entry. Match the file's heading level (`###` unless the file uses `##`):

```markdown
### [YYYY-MM-DD] Resolution: <decision point>

**Context**: <the task that raised it; the entries in conflict>
**Decision**: <what binds now, in the user's words>
**Status**: active
**Supersedes**: [YYYY-MM-DD] <exact heading title>; ...
**Scope**: <what this covers, and what it does not>
**Revisit when**: <condition, or "user reopens it">
**Resolved-by**: user, YYYY-MM-DD
**Tags**: <the thread's tags, so the next lookup finds this entry>
```

Cite superseded entries by date and exact heading title only; line numbers shift when entries are added. List in `Supersedes` only entries the user agreed are replaced. An entry that stays valid for a narrower scope goes in `Scope`, not `Supersedes`. In a Mycelium repository, this edit is an ordinary `.living/` update; if a Mycelium hook then asks for post-action updates, follow it. Write nothing if the user did not confirm, and do not record inferred resolutions.

## 5. Report

End with a short table, one row per touched decision point: the point, the binding entry (date, title, line) or `contested`, the rule that settled it (`supersedes`, `scope`, `compatible`, `user`, or `contested`), and what it means for the task. Below it, list any entry written, and any contested point carried forward. When called from grill, this table is `repo` or `user` evidence for the plan; a `contested` point becomes one of grill's questions or a `DECISION_REQUIRED`.

## 6. Glossary and research-note modes

- **Glossary (`GLOSSARY.md` / `ITERATIONS.md`)**: align domain and analysis terms using `templates/GLOSSARY.md`, `templates/ITERATIONS.md`, `references/glossary-format.md`, `references/grilling-rounds.md`, `references/iteration-log.md`, and `scripts/check_terms.py`. In `ITERATIONS.md` package-maintenance loops without a metric, allow and record `"no code change necessary"` outcomes when current behavior holds ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md), Tip 4).
- **Research note**: Adapted from Matt Pocock's research skill (MIT). Build a sourced pre-plan research brief checked by `scripts/check_note.py` (see `references/note-format.md`, `references/lit-policy.md`, `references/sources.md`, `references/agent-brief.md`). Every citation must hold a pinned identifier and every source row must resolve cleanly. Use this mode for Tip 1 capability-gap checks (before building and repeated before release) across registries, release histories, and benchmarks, verifying every LLM-suggested package or DOI against primary sources ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md)).
