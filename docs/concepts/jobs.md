# The five jobs

Lucid Lab keeps analysis decisions with the researcher. Before a run it shows each consequential choice with its source. After a run it shows where the record departs from the approved plan, and it shows an unchecked item as a gap. Whether researchers decide better or faster with it was not tested.

This page maps every skill, typed command and hook to the job it serves. The map describes what each one shows or does. It makes no claim about the result for the researcher.

## The five jobs

| Job | The researcher's question | What the plugin shows or does | Guide |
|---|---|---|---|
| Decide | Which choices are mine, and what is the source of each? | Each consequential choice appears with its source before anything runs. | [Plan an analysis](../guides/plan-an-analysis.md) |
| Check | Do the run and the claims match what I approved? | A plain comparison of plan, record and outputs. An unchecked item is shown as a gap. | [Verify and record provenance](../guides/verify-and-provenance.md) |
| Stay oriented | Where does this analysis stand, and what changed? | Short cards and change reports built from files. | [Stay oriented](../guides/stay-oriented.md) |
| Leave a record | Can a second reader follow this without me? | Provenance, reports, handoffs and a fixed layout. | [Hand off](../guides/hand-off.md) |
| Learn | What went wrong before, and what did the agent assume? | Explanations on request; an accepted learning becomes a test. | [Harden against repeats](../guides/harden-against-repeats.md) |

Control is the mechanism under Decide and Check. The gate makes an approval name what may run, and receipts give `verify` records to compare with the plan. The gate is not a job of its own. The [control model](control-model.md) lists the seven promises that describe how it behaves.

Checking means comparing the run with the plan. Review of code and statistics stays with `review`.

The Learn job rests on `.living/learnings.md` (`harden` and its `reflect` mode). Lucid Lab keeps no second memory.

Release reviews record each function's job beside its score on the seven promises.

## The four primary entry verbs

Daily work starts from four primary entry verbs; the other 20 skills remain available as aliases and specialists when needed (`where --skills` lists all 24):

| Verb | Command | Role | Specialist skills |
|---|---|---|---|
| Plan | `/lucid-lab:grill` | Plan & source every consequential choice (gate on or off) | `plan-review`, `data-contract-check`, `decision-status`, `new-analysis` |
| Run | `/lucid-lab:analyze` | Run approved analysis work with conventions and lint | `explore`, `check-first`, `iterate`, `diagnose-result`, `goal-run`, `ingest` |
| Verify | `/lucid-lab:verify` | Check receipts, outputs, and manuscripts; write provenance | `track-changes`, `review`, `codex-review`, `report` |
| Orient | `where` / `/lucid-lab:where` | Orient, switch focus, and pick a specialist skill | `handoff`, `ideas`, `harden`, `transfer`, `core`, `init` |

## Skills

All 24 skills, one row each. "control-only" means the skill is part of the mechanism and serves no job by itself.

| Skill | Job | What it shows or does |
|---|---|---|
| `grill` | Decide | Quotes your question from what you typed, writes a sourced plan, builds visual decks, manages analysis maps, and formats collaborator questionnaires. |
| `plan-review` | Decide | Challenges a plan before approval. `review_packet.py` sends nothing without your typed `send packet <digest>`. |
| `data-contract-check` | Decide | Checks a plan's data assumptions against the sample table, read-only. |
| `decision-status` | Decide, Leave a record | Resolves which past `.living/decisions.md` entry binds, maintains `GLOSSARY.md`/`ITERATIONS.md`, and drafts cited pre-plan research notes. |
| `iterate` | Decide, Check | Runs experiment trees on one fixed command, package check loops (`check_summary.py`), or external search engines (`--mode method` adds frozen evaluator). |
| `explore` | Decide, Learn | Routes ungated `mode explore` goals to empirical pilot tests, throwaway prototypes, hillclimbing, or blinded arenas, logging every decision and improvisation for end-of-run feedback. |
| `verify` | Check, Leave a record | Opens with five summary rows, audits manuscripts (`verify manuscript`), and writes provenance (`PROVENANCE.md`, `disclose`, `crate`). |
| `track-changes` | Check, Stay oriented | Shows what changed against the approved plan (`--explain <item_id>`). |
| `check-first` | Check, Decide | Writes known-answer checks before code, prototypes on toy datasets, and enforces plot-first evidence for conclusions. |
| `diagnose-result` | Check, Leave a record | Ranks hypotheses for surprising/failing results, diffs tables, and audits directory structure (`diagnose structure`). |
| `where` | Stay oriented | Shows the analysis orientation card, switches focused folders (`focus`), prints the skills router (`--skills`), and re-pitches summaries. |
| `handoff` | Stay oriented, Leave a record | Writes a short `HANDOFF.md`, arms cross-session resume (`handoff request|arm`), and runs cold-reader checks (`handoff test`). |
| `ideas` | Stay oriented | Parks ideas in `todo/`, triages `todo/TODO_REGISTRY.md`, and brainstorms research directions. |
| `report` | Leave a record | Fills the Quarto report (`reports/<name>.qmd`) or routes Mycelium LaTeX/HTML reports with claim-ledger checks. |
| `new-analysis` | Leave a record | Scaffolds one analysis layout that every skill reads. |
| `harden` | Learn | Reflects on a work stretch to propose `.living/learnings.md` entries and ships structural mitigations as tests. |
| `init` | control-only | Turns the approval gate on (`--preset standard|strict|minimal`), lays out new repos, or builds cluster setup wizards. |
| `core` | Stay oriented, Leave a record | Initializes and maintains `.living/` decisions, learnings, findings, conventions, and data lineage. |
| `analyze` | Decide, Check | Runs computational analyses using registered datasets, installed convention packs, and validation checks. |
| `review` | Check | Audits analytical code, statistical methods, bioinformatics pipelines, and stated results against output tables. |
| `ingest` | Leave a record | Imports raw datasets with metadata, provenance, schema validation, and `DATA_MANIFEST.md` updates. |
| `transfer` | Learn | Proposes `.living/learnings.md` transfers across related subprojects, and writes them after you confirm. |
| `codex-review` | Check | Fixes Codex PR review comments with a branch-wide error-pattern sweep and verified reply. |
| `goal-run` | control-only | Runs an approved plan hash as a bounded `/goal` contract with `L1`–`L4` checks, auto-handoff, and optional SLURM watch. |

## Typed commands

Typed commands are the ones in [Commands](../commands.md). The gate reads them only from your prompt.

| Command | Job | Note |
|---|---|---|
| `approve`, `approve plan`, `approve amendment` | Decide | The decision itself, typed by you. |
| `card <hash>` (`checks`, `diff`, `full`) | Decide | Shows the evidence behind the card. |
| `freeze`, `approve freeze` | Check | The diff since approval, reviewed once before a reportable run. |
| `allow explore`, `stop explore` | Decide | Keeps exploration apart from results. |
| `send packet` | Decide | Consent to send one review packet. |
| `approve <number>` | Decide | Answers the comprehension question when `checkpoint_steps` is set in `gate.json`; off by default. |
| `focus`, `where` | Stay oriented | Name the analysis; show its card. |
| `hints on`, `hints off` | Stay oriented | One-line suggestions of the next command. |
| `confirm write` | control-only | Consent record for one write; opt-in. |
| `gate off`, `gate on`, `/goal` | control-only | Switch the mechanism. |

## Hooks

| Hook or module | Job | Note |
|---|---|---|
| `gate.py` prompt event | Decide, Stay oriented | Reads typed approvals; answers `card`, `where` and `focus`. |
| `gate.py` stop event | Decide | Shows the card and pins the `Inputs:` files. |
| `gate.py` tool event (deny) | control, serves Decide | Denies a covered run that no approval names, of the command forms it reads. The deny message names the missing approval. |
| `gate.py` post event | Check | Writes receipts for `verify` and a re-pin notice when a reviewed script changed. |
| `whereami.py`, `focus.py` | Stay oriented | Build the `where` card and the focus line. |
| `resume_run.py` | Stay oriented | The handoff chain. |
| `evidence.py`, `provenance.py` | Leave a record | Portable evidence handoff and verify bundles. |
| `analysis_paths.py` | Leave a record | One reader for the analysis layout. |
| `validation.py` | Check | Validation bindings; records who defined a check. |
| `loop_guard.py` | control-only | Guards frozen branches and the evaluator under `iterate`; off by default. |
| `confirm_write.py` | control-only | Opt-in write consent. |
| `shellwords.py`, `plantable.py`, `stateio.py`, `gate_run.py`, `py.sh`, `llpy` | control-only | Parsing, state and loading. |

```{toctree}
:hidden:
:caption: Concepts
:maxdepth: 1

control-model
gaps-and-passes
not-guaranteed
analysis-layout
../approval-gate
../verification
../focus-and-track-changes
../five-safes
../validation-recipes
../mycelium-integration
```
