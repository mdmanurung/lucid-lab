# Frequently asked questions

Answers to common questions about Lucid Lab's dual-mode workflow, approval gate, verification
statuses, and host setup. Don't see your question here? Open an issue on
[GitHub](https://github.com/mdmanurung/lucid-lab/issues).

## When should I use `mode explore` versus `mode mindful`?

Use **`mode mindful`** (the default) for any work whose numbers, tables, or figures may enter a
report, manuscript, or downstream decision: covered scripts require an approved plan card, leave
receipts, and can be audited with `verify`. Use `mode harness <default|supervised|airlock>` (or
`mode preview`) to tighten write scope and spawn caps without editing JSON.

Use **`mode explore`** (with `/lucid-lab:explore`) for throwaway pilots, prototyping, parameter
hillclimbing, or blinded comparisons where approval friction slows down discovery. `mode explore`
is session-scoped (new sessions return to `mindful` automatically), keeps a 2-rule safety fuse
protecting `data/raw/` and git history, and marks outputs as non-reportable. To promote a winning
finding into reportable work, run `hooks/ll verify promote <episode_id>`, type `mode mindful`, and
approve a fresh `/lucid-lab:grill` plan with new `Outputs:`.

## Why did typing "yes" or "sounds good" not approve my plan?

Approval is explicit by design. Only exact typed commands — `approve`, `approve plan <hash>`,
`approve amendment <hash>`, or `approve freeze <hash>` — sent as your whole message register an
approval. Conversational replies like `"yes"` or `"sounds good"` stay ordinary chat messages so an
agent cannot treat discussion as permission to execute. See [Approve](approve.md) and
[E01](examples/E01-chat-yes-is-not-consent.md).

## What is the difference between `CONFORMS`, `CONFORMS_WITH_GAPS`, and `qualified`?

- **`CONFORMS`** means every planned step ran as approved and nothing in the record is missing or
  contradictory.
- **`CONFORMS_WITH_GAPS`** means nothing contradicted the plan, but at least one item could not be
  checked (for example a missing linter, a prose-only Validation cell, or an unrecorded Codex exit
  status). A gap is never silently upgraded to a pass.
- **`DOES_NOT_CONFORM`** means a blocking discrepancy occurred (failed step, changed pinned input,
  script edited after running, unpromoted explore output, or mismatched claim).
- **`qualified`** is reported separately from `CONFORMS`: it confirms all seven record-completeness
  dimensions (`authorization`, `completion`, `code and input identity`, `lineage`, `required
  validation`, `claim linkage`, and zero open gaps/blocks). Neither status proves scientific
  validity. See [Verification](verification.md).

## What happens if a script is edited after I approve a plan?

The gate does not block edits to scripts listed in an active plan; instead, it **re-pins** the
edited script and posts a notice naming what changed. Before producing reportable results, type
`freeze <hash>` to review every diff since approval, type `approve` on the freeze card, rerun the
covered steps, and run `verify`. See [Amend, freeze, re-scope](guides/amend-freeze-rescope.md) and
[E06](examples/E06-edited-script-repinned.md).

## Do I need `.living/` project memory to use Lucid Lab?

No. Every planning, gating, dual-mode, verification, and handoff workflow works in any plain git
repository with no `.living/` folder. Run `/lucid-lab:core living-init` only when you want
persistent `.living/decisions.md`, `.living/learnings.md`, claim-ledger tracking, convention packs,
and data-lineage extraction. See [Living repositories and plain repositories](guides/with-mycelium-or-plain-repo.md).

## How do Claude Code, Codex, OpenCode, and Antigravity differ?

All four hosts share the same 20 skills and Python 3.12+ gate runtime, with small host-level
differences in hook metadata:

- **Claude Code & Antigravity:** full hook support including exit status in receipts (Antigravity
  reads transcript/conversation store when present), task tracker, and subagent `handoff test`.
- **OpenCode V2:** full hook support and shell exit status via the Node adapter (`opencode/`); no
  task tracker.
- **Codex CLI 0.160.0+:** requires trusting hooks in the Codex desktop app; Codex post hooks do not
  deliver command exit codes, so receipts record `unknown` (shown as a verification gap).

See the full matrix in [Host compatibility](installation.md#host-compatibility).

## Is the approval gate a security boundary?

No. The gate is a cooperative control that catches ordinary agent mistakes and leaves an auditable
record. It inspects shell commands and edit tools that pass through host hooks; anything you run in
your own terminal or RStudio, untraced build wrappers (`make`, `pixi run`, `just`, `npm run`), or
MCP notebook execution tools are not seen. See [What is not guaranteed](concepts/not-guaranteed.md).

## How do I upgrade from a standalone Mycelium install?

Install Lucid Lab for your host, run `/lucid-lab:init` migrate mode (or
`hooks/ll migrate --scan <parent-dir> --dry-run` from a checkout) across repositories that used
earlier plugins, review any `NEEDS YOU` lines, and then uninstall the superseded plugin. See
[Installation](installation.md#upgrading-from-mycelium-or-mycelium-extra).
