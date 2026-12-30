---
name: ideas
description: Park a passing idea into todo/, triage open ideas in todo/TODO_REGISTRY.md, or brainstorm research directions using Mycelium persona conventions. Use on "idea:", "park this", "triage ideas", or "what are we missing?"; never starts work unasked.
---

# Lucid Lab: Ideas

Capture passing ideas without breaking flow, triage open ideas when asked, or run structured multi-persona brainstorming.

## 1. Capture

1. Title: the first 8 words of the idea. Description: the full text, verbatim.
2. Fixed fields: Priority `idea`, Status `open`, Category `idea`, Date today (`date +%F`), Author `git config user.name` (else `unknown`).
3. Notes: one line of context that costs no questions: branch (`git branch --show-current`), the analysis folder or file being worked on, and the active plan hash if a grill card is waiting.
4. Capture using [scripts/capture.py](scripts/capture.py). Find Mycelium's `skills/core/scripts/upsert_table_row.py` through the project's `.mycelium/plugin-root`, else `<skill-dir>/../core/scripts/upsert_table_row.py`. Use the Python runtime required by the installed helper.
5. Save the user's exact text to a temporary input file. Run the capture helper from stdin: `<skill-dir>/../../hooks/llpy - --plugin-root=<skill-dir>/../.. --root=<project> --helper=<upsert_table_row.py> --python=<Mycelium Python> --text-file=<input file> --context=<branch, current file/folder, pending plan hash> < <skill-dir>/scripts/capture.py` (`--plugin-root` is where it finds `hooks/stateio.py`). It creates the minimum Mycelium item format shown by the helper, reserves the slug exclusively, and serializes captures through the File-keyed registry update (`--key-column 7`). Identical titles retain separate files and rows. Table cells escape pipes/newlines; Description preserves the user's words.
6. If publication fails, report the saved idea and recovery record; do not plain-edit the registry or claim successful capture. After fixing the helper/runtime, use the same command with `--recover` instead of `--text-file`. Recovery is idempotent and preserves changed files for review. Never create another item to retry a pending capture.

## 2. Reply

One line, then continue the task you were doing:

`Parked: <title> → todo/<slug>.md`

Append ` (plan <hash> still waiting)` when a grill card shown in this conversation has not been approved. Approval needs only `approve`, so this reply does not cancel it.

## Limits

- Write only under `todo/`. No analysis code, no `.lucid-lab/`, no `.living/`, no git commit.
- Do not start the idea, even when it looks quick. Triage or an explicit user request chooses what to work on next.
- Several ideas in one message: one file and one row each, one reply line.

## Triage mode

When the user asks to triage or review `todo/TODO_REGISTRY.md`: read open entries, score each using [references/triage-rubric.md](references/triage-rubric.md), propose which to promote (`grill` / `new-analysis`), defer, or close, and wait for the user's choice before updating `todo/` or `.living/ideas.md`. When `.lucid-lab/gate.json` sets `confirm_writes` to true, first run `<skill-dir>/../../hooks/llpy <skill-dir>/../../hooks/confirm_write.py prepare --kind idea-triage --target <each file to change>`, show the `confirm write <id>` line, and write only after the user types it.

## Brainstorm mode

When asked for fresh perspectives or creative angles in a Mycelium repo: gather manifests (`ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, `ALGORITHM_MANIFEST.md`) and run a bounded in-session 3-lens brainstorm (e.g., skeptical methodologist, domain specialist, and statistical robustness reviewer) — or, when the user asks to test competing hypotheses empirically, route to opt-in `/lucid-lab:explore` (`arena` playbook). Summarize candidate directions (optionally writing to `analysis/ideas/<session-name>/00_index.md` and registering in `ANALYSIS_MANIFEST.md` when asked to persist), and offer to promote selected ideas to `todo/` with the capture step in section 1.
