# Reference

Every command you type and every skill, on one page. To learn the loop first, start with [Plan](plan.md). The [jobs page](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/concepts/jobs.md) groups the skills by what they are for.

## Typed commands

Send each as the whole message. The gate answers these itself; the gate reads them only from your prompt and denies a Bash call that hands them to `claude`, `codex` or `opencode`. A script that starts a host some other way is not read. Case is ignored. A hash is the 8 hex characters on a card.

| You type | Meaning |
|---|---|
| `approve` | Approve the plan card shown last. |
| `approve plan <hash>` | Approve an older waiting plan card by hash. |
| `approve amendment <hash>` | Approve an amendment card. |
| `approve freeze <hash>` | Approve a freeze card: the pins become the scripts you reviewed. |
| `approve <number>` | Answer the comprehension question when `checkpoint_steps` is set. |
| `card <hash>` | Show the full card. Add `checks` or `diff` for one part. |
| `freeze <hash>` | Show the freeze card: scripts changed since approval, with diffs. |
| `allow explore`, `explore on` | Allow exploratory runs (prefixed `LUCID_LAB_EXPLORE=1`) for this session. |
| `allow explore <hash>`, `explore on <hash>` | The same, limited to that plan's analysis paths. |
| `stop explore`, `explore off` | End the explore permission. |
| `gate off`, `gate on` | Switch the whole gate off or on. While off, the gate checks and records nothing. The task tracker keeps running. |
| `/goal <condition>` | Claude Code command. The gate pauses itself until the goal ends. |
| `send packet <12-64 hex>` | Consent to send one prepared review packet. |
| `confirm write <8 hex>` | Consent to one pending write, when `confirm_writes` is on. |
| `hints on`, `hints off` | Turn one-line command suggestions on or off. |
| `focus <folder>` | Say which analysis this session works on. Also `focus status` and `focus end`. |
| `where`, `where short`, `where all` | A short card for the focused analysis: aim, where it stands, what to do next. Answered by the gate (the gate must be on; otherwise use `/lucid-lab:where`); nothing is run. |

Only the exact words count. `approve it` is an ordinary message and approves nothing.

## Task tracker words

Claude Code only. The [task tracker](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/task-tracker.md) reads these from your prompt.

| You type | Meaning |
|---|---|
| `accept` or `accept <task>` | Work through that checklist without asking to continue. It approves no plan. |
| `note: <text>` | Add the text to today's lab notebook page. The agent does no other work for that message. |
| `tracker off`, `tracker on` | Stop or resume the task tracker in this project. |

## Skills

Claude Code, OpenCode, and Antigravity: `/lucid-lab:<skill>`. Codex: `$lucid-lab:<skill>`. Skills marked (you) run only when you call them. Script-backed commands are also runnable directly via `hooks/ll <command> [args...]` (`hooks/ll --help`).

| Skill | What it does |
|---|---|
| `grill` | Turns a task into a sourced, numbered plan and waits for approval; includes `visual`, `map`, and `questionnaire` modes. |
| `init` (you) | Turns on the approval gate (`--preset standard|strict|minimal`), lays out new repos, builds cluster setup wizards, or migrates legacy `mycelium` / `mycelium-extra` repos (`hooks/ll migrate`). |
| `verify` | Checks what ran against the approved plan, audits manuscripts (`verify manuscript`), and writes provenance (`PROVENANCE.md`, `disclose`, `crate`). |
| `plan-review` | Challenges a plan before approval. `review_packet.py` sends nothing without your typed `send packet <digest>`. |
| `new-analysis` (you) | Scaffolds an analysis folder with stubs, plot theme, plan, Snakefile, and `run.sh`. |
| `report` (you) | Fills the Quarto report after a run (`report artifact` builds a private evaluation page) or routes Mycelium LaTeX/HTML reports with claim-ledger checks. |
| `data-contract-check` | Checks a plan's data assumptions against the sample table, read-only. |
| `decision-status` (you) | Resolves contested `.living/decisions.md` threads, maintains `GLOSSARY.md`/`ITERATIONS.md`, and drafts cited research notes. |
| `track-changes` | Shows what changed against the approved plan, read-only. |
| `where` (you) | Shows the orientation card for one analysis, switches focused folders (`focus`), prints the skills router (`where --skills`), and re-pitches summaries. |
| `handoff` (you) | Writes a short `HANDOFF.md`, arms cross-session resume (`handoff request|arm`), runs cold-reader checks (`handoff test`), and prints `handoff bg`. |
| `harden` (you) | Reflects on a work stretch to propose `.living/learnings.md` entries and ships structural mitigations as tests. |
| `check-first` | Writes invariants/known-answer checks before analysis code, prototypes on synthetic toys, and enforces plot-first evidence for conclusions. |
| `diagnose-result` (you) | Finds why a result looks wrong, unstable, or slow, diffs tables, and audits directory structure (`diagnose structure`). |
| `iterate` (you) | Runs experiment trees on one fixed command, package check loops (`check_summary.py`), or external search engines. |
| `ideas` | Parks an idea in `todo/`, triages `todo/TODO_REGISTRY.md`, or brainstorms research directions. |

## Mycelium skills

These six skills are absorbed from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) by the Mycelium Contributors and live directly under `skills/`. They use the same `/lucid-lab:<skill>` form. Mycelium's `harden`, `report`, and `ideas` are merged into `harden`, `report`, and `ideas` above, and upstream maintainer meta-skills (`develop`, `lifecycle-audit`) are retired.

| Skill | What it does |
|---|---|
| `core` | Sets up and maintains a living repository: `.living/`, manifests, conventions, decisions. `migrate` moves an older project to this plugin. |
| `analyze` | Runs an analysis with the repository's datasets, conventions and validation rules. |
| `review` | Reviews analysis code and statistics, and checks stated results against output tables. |
| `ingest` | Adds files or datasets with metadata, provenance and a manifest entry. |
| `transfer` | Carries learnings across sibling projects. |
| `codex-review` | Answers Codex review comments on a pull request. |
| `develop` | For changing the Mycelium code itself (includes skill authoring guidelines). A maintainer tool. |
| `lifecycle-audit` | Smoke-tests the Mycelium hooks in a real host session. A maintainer tool. |

## Limits

- The gate reads the words of a shell command. It does not trace `make`, scripts outside `gated_paths`, or MCP notebook tools.
- A script edited after approval is re-pinned with a notice, not blocked.
- While the gate is off, it records nothing, so `verify` reports those runs as missing.
- An internal gate error fails open and says so, unless `on_error` is `"deny"`.

## What the gate recorded

:::{figure} figures/scenario/session-timeline.svg
:alt: Timeline of one session in seven events: plan shown, a run denied, plan approved, three runs with receipts, verification.
:width: 90%

Each mark is an event the gate recorded in the walkthrough session: the card shown, a run denied before approval, your approval, three covered runs with their receipts, and the verify check. `verify` reads these records, not the chat.
:::

## Full reference

- [Gate reference](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/reference/gate.md)
- [Skill reference pages](https://github.com/mdmanurung/mycelium-extra/tree/main/docs/reference/skills)
- [Advanced use](https://github.com/mdmanurung/mycelium-extra/blob/main/docs/advanced.md)
- [Changelog](https://github.com/mdmanurung/mycelium-extra/blob/main/CHANGELOG.md)
