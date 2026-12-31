---
name: harden
disable-model-invocation: true
description: Ship one Mycelium learning's structural_mitigation_candidate as a real test, then mark the learning structural.
---

<!--
Merges two skills, both MIT licensed: harden from Mycelium 0.11.0
(https://github.com/arjunrajlaboratory/mycelium@53772de, Copyright (c) 2024
Mycelium Contributors) and lucid-lab's own harden, Copyright (c) 2026
Mikhael Manurung, which Mycelium's version was adapted from.
-->

# Lucid Lab: Harden

Turn a learning the project keeps having to remember into a test that remembers it. Mycelium counts a learning as `structural` only once its check has shipped; until then it stays `ambient-awareness`, the weakest kind. This skill ships the check. One learning per run. Adapted from Matt Pocock's writing-for-agents skill (MIT).

## 1. Find a candidate

- Requires `.living/learnings.md`. Without it, say so and stop.
- `rg -n 'structural_mitigation_candidate' .living/learnings.md`, then read each matching entry (it starts at the `### [YYYY-MM-DD]` heading above the match; older projects may use a legacy `## [YYYY-MM-DD]` heading).
- Keep entries whose `mitigation_type` is `ambient-awareness` and whose candidate names a concrete check: a function, file, column, or assertion. Skip the template placeholder and vague candidates ("be careful with X"). Leave `convention` entries and entries with no `mitigation_type` alone: a convention entry is already enforced, and an untyped entry needs its type derived first. An entry marked `structural` whose check never shipped re-derives to `ambient-awareness`, which makes it a candidate. The type follows the rule in `<skill-dir>/../core/templates/learning-entry.md`.
- A candidate that places its check in analysis code ("In `analysis/.../x.py`, assert ...") still qualifies when the check reads a file a test can read too: show it with "(check moves to a test)". If it checks a value only the running script holds, skip it and say why: it belongs to a grill plan and a re-run.
- Show at most five, newest first: date, title, the candidate in one line. The user picks one. If none qualifies, say so and stop.

## The correct ladder: fix at the highest level that works

A repeated mistake is one that has happened twice. Before section 2, ask which level removes it, and take the highest that works. Say why each higher level did not work. Idea from pstack (MIT, cursor/plugins): correct.

1. **Structure.** One owner for each piece of state, one supported way for each task, internals hidden so the wrong import fails, one source for any hand-synced list, old paths deleted so no agent copies them.
2. **Types.** Make the bad state impossible to write (a class, an enum, a checked constructor).
3. **A lint whose message names the fix.** The error names the file, function or type to use instead. Where the bad pattern is already common, fail only when a change adds more.
4. **A test.** Sections 2 to 4 below. It tests behaviour through a public name, and it must fail on the real past mistake.
5. **Docs or an agent rule, last.** Only for judgment calls: nothing fails when a reader skips them.

Levels 1 to 3 change package or repository code. Make that change only when the user approves it, and never in analysis code, which belongs to a grill plan and a re-run. When the choice is level 4, go on with sections 2 to 4.

For a level 1 to 3 fix, show the user the change (the files and the diff) and the reproduction of the past mistake, and make the change only after a yes. Then prove it on the reproduction: before the change the mistake goes through, and after it the wrong import fails, the bad state cannot be written, or the lint fires with its message. Show both results. If the mistake still goes through after the change, revert the change, stop, and leave the entry `ambient-awareness`. Then go to section 4, and record the changed file (or the lint rule) in place of a test path.

The learning becomes `structural` only for a level 1 to 4 fix that ships and is proved on the reproduction (section 3 for a test); a docs-only fix leaves it `ambient-awareness`.

## 2. Place the test

- Follow the repository's test setup: `pytest.ini`, `[tool.pytest]` in `pyproject.toml`, `tests/testthat/`, or existing `test_*.py` files and how they are run (check `README`, `MYCELIUM.md`, `AGENTS.md`, `CLAUDE.md`).
- With no setup, create `tests/test_<slug>.py` (stdlib `assert`, runnable with `python3`) or `tests/testthat/test-<slug>.R`.
- Never place the test under the approval gate's gated paths (`gated_paths` in `.lucid-lab/gate.json`; default `analysis/**`, `nbs/**`) or any path listed in `ANALYSIS_MANIFEST.md`. Never edit analysis code. A check inside analysis code changes what ran, so it belongs to a grill plan and a re-run, not to this skill. For a candidate placed in analysis code, write the same assertion in the test, reading the file the analysis reads or writes, and leave the script as it is.
- Name the test after the learning and cite it in a one-line comment: `# Guards learning "<title>" (.living/learnings.md, <date>).`

## 3. Prove it guards something

Do not write the test file yet. Show the user the proposed test (path and body) and the reproduction it will use, and ask whether that reproduction really is the problem the learning describes: you chose it, and a wrong reproduction makes a worthless test. Write the file only after the user says yes; if they correct the reproduction, revise and ask again.

A test guards something only if it fails when the learning's problem is present and passes now. How to make the problem present depends on what the test checks:

- **A data check** (a column, a sample count, a file format) asserts a property of a file. Its red run feeds the same assertion a small fixture, built in the test or a temporary file, that recreates the bad data.
- **A code check** (a function's behaviour) passes on the problematic input once the fix is in. Its red run is against the unmitigated implementation: the commit before the fix, checked out in a temporary `git worktree` (it holds only tracked files, so copy the new test into it), or the fix monkeypatched out inside a throwaway run. It must fail on its targeted assertion: a missing test, import error or collection failure is not a red run. Then delete the copied test and remove the worktree with `git worktree remove <path>`. Never edit the repository's code to stage the red run, and never keep a test that fails on the input it is meant to handle.

Then the green run: the test must pass on the current code or data. Show both runs.

If it cannot be made to fail in its red run, it guards nothing: delete the test file you wrote, stop, and leave the entry `ambient-awareness`. If it fails on the current code, the problem is live: report it, and do not mark the learning structural.

For a data learning (a column, a sample count, a file format), the test may read the repository's data file. If that file is large or git-ignored, say the test only runs where the data exists.

In package maintenance ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md), Tips 4 and 6), audit AI-proposed fixes and regression tests to confirm they test actual failure modes and introduce no regressions; if reproduction shows current behavior is already valid within documented scope, stop and report that **no code change is necessary** (changing nothing).

## 4. Record, after the user confirms

Show the test path (or the changed files), both runs, and the exact edit, then ask. After the user confirms, edit only that entry:

- `**mitigation_type**: structural`
- Append to the `**structural_mitigation_candidate**:` line: ` Shipped: \`<test path, or the changed file or lint rule for a level 1 to 3 fix>\` (layer L1–L4 per [../verify/templates/validation_recipe.md](../verify/templates/validation_recipe.md), YYYY-MM-DD).`

Change no other field or entry. Do not commit. This confirmation is the agent's instruction, not a gate rule: nothing enforces it, unless `.lucid-lab/gate.json` sets `confirm_writes` to true. Then, before writing the test file (section 3), run `<skill-dir>/../../hooks/llpy <skill-dir>/../../hooks/confirm_write.py prepare --kind harden --target <test path or changed file> --target .living/learnings.md`, show the user the `confirm write <id>` line, and write either file only after they type it: the gate denies both before. If Mycelium's Stop hook asks for `.living/` updates afterwards, follow it. End with one line: the learning, the test path (or the changed file), and how to run it.

## Reflect mode (harvest learnings)

Before hardening, use reflect mode after a long stretch or loop: read conversation corrections, `logs/decisions.tsv`, `tree.py summary`, and `.living/learnings.md` read-only; filter for durable, actionable findings (never data results or impactful-choice defaults); present proposed `.living/learnings.md` entries or skill edits and wait for confirmation before writing. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.

## Seam-TDD mode (check before code)

When writing known-answer invariants or seam checks before analysis/package code, follow seam-TDD. Adapted from Matt Pocock's tdd skill (MIT). A check tests an invariant or known answer; it never scores biology or proves a scientific claim.

1. **Audit methods, APIs, and dependencies first** ([../core/references/scientific-rigor.md](../core/references/scientific-rigor.md)): verify external library APIs, statistical formulas, defaults, pinned versions, and licenses against primary docs, enforce **Five Safes** least-privilege boundaries (no unredacted identifiers or widened permissions), check donor/group split boundaries against leakage, and flag any unverified item as `gap` on the `card`.
2. **Agree seams & pick one whole-unit slice** ([references/seams-and-slices.md](references/seams-and-slices.md)): propose each `outputs/<stem>/` seam with what a check catches and misses, wait for user agreement, and start with a few whole units (donors/batches, never random rows). Place check files outside `gated_paths` (e.g., `checks/<stem>/`, pinned under `test_paths`), writing JSON `status: passed|failed|unsupported`.
3. **Derive expected values independently** ([references/independent-truth.md](references/independent-truth.md)): use hand-worked literals, simulated truth, published values, or within-donor negative controls — never the code under test or prior output. Avoid tautological, method-coupled, or horizontal-slicing checks; any unapproved tolerance is an impactful choice (stop and ask).
4. **Red, then green, then widen:** watch the check fail on a wrong/missing step (`<skill-dir>/../../hooks/llpy <skill-dir>/examples/paired_check.py wrong` exits 1; `... right` exits 0), write only enough code to pass, then widen to full data.

During package iteration ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md), Tip 6), seam checks establish **Levels 1–3 verification and functional behavior**, never **Level 4 biological validity**. Inspect AI-written tests so they assert independent expectations and failure modes rather than crash-free execution.
