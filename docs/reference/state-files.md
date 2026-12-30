# State files reference

lucid-lab keeps its working records in two places:

- `.lucid-lab/` at the project root: short-lived execution state written by the gate and a few skills. `init` adds it to `.gitignore`. It stays local to the clone and is not project knowledge.
- `provenance/` inside an analysis folder: the permanent record `verify write` saves after you confirm. Commit it with the analysis.

The agent cannot write into `.lucid-lab/` through the file tools, and the gate denies the shell forms it recognises ([Gate](gate.md#forms-the-gate-does-not-trace) lists the exceptions). Only the user's typed commands and the gate's hooks write approvals.

The `report artifact` page and the `grill visual` deck are not state. They go to `.lucid-lab-artifacts/` at the project root, next to the state folder (`<name>.html`, and `grill-<slug>.html` with its `grill-<slug>.json`), and `init` gitignores that folder. The agent can write there; the state-folder guard does not cover it.

**The last column was ratified.** The 1.x column was ratified on 2026-12-01 (UD-62): a file marked Yes stays readable by every 1.x release. "No" means the format may change in any release. UD-62 freezes every state file that was unlisted, so no row is undecided. See [Compatibility](compatibility.md).

The `.jsonl` logs and `explore.log` only grow. Nothing trims them.

## `.lucid-lab/`

| Path | Written by | Read by | Holds | 1.x |
|---|---|---|---|---|
| `gate.json` | you (`init` creates it once) | gate, `init --diagnose`, `verify` | the settings ([gate.json](gate-json.md)) | Yes: the 25 keys |
| `write-pending/<id>.json` | `confirm_write.py prepare` (a skill) | gate | a write awaiting `confirm write <id>` | No |
| `write-consent/<id>.json` | gate, on your `confirm write <id>` | the skill | the consent, valid 1 h | No |
| `approvals/<hash>.json` | gate, on your `approve` | gate, `verify`, `track-changes` | the approved plan text, its pins and script pins, session, time. Never deleted. | Yes, readable forever |
| `approval-instances/<hash>/<id>.json` | gate, on your `approve` | `verify`, `track-changes` | the immutable freeze of one approval (`lucid-lab.approval-instance.v1`) | Yes (v1) |
| `approvals.jsonl` | gate | nothing | one latency line per approval | No |
| `pending/` | gate | gate, `verify` (plans shown but not approved), `handoff` (by content) | per session: plans shown (text, pins, card). Also hidden bookkeeping files per session: `<session>.lint/` (open lint findings per script), `.lint-shown`, `.lint-note-*`, `.lint-stop-blocked`, `.focus-notices.json`, `.explore-seen`, `.hints.json`, `.checkpoint` | Yes for the plan entries; the bookkeeping files are not promised |
| `script-pins/<hash>.json` | gate | gate, `verify` | scripts pinned at their first covered run, until the plan is approved again | Yes |
| `scripts/` | gate | `verify`, `track-changes` | kept copies of pinned scripts up to 256 KB, for diffs | Yes |
| `repins/<hash>.jsonl` | gate | `verify`, `track-changes` | append-only journal of scripts re-pinned after an edit | Yes, readable forever |
| `receipts.jsonl` | gate (post hook) | `verify`, `track-changes`, `init --diagnose` | one line per covered run (`lucid-lab.receipt.v1`) | Yes (v1). Older receipts with no exit status or no `launch_match` must stay readable. |
| `launches/` | gate (pre hook) | gate (post hook), `verify` | one record per gated launch until its call reports back; `launches/abandoned/` keeps records never taken | Yes |
| `denies.jsonl` | gate | nothing | one line per denied tool call | No |
| `gate-errors.jsonl` | gate hook entry point (`gate_run.py`) | `verify` (a gap in the plan's window), `init --diagnose` | internal gate errors | Yes |
| `gate-errors.seen.json` | gate hook entry point (`gate_run.py`) | the same entry point | which gate errors recent sessions already showed (event, error, outcome, host; a few sessions, oldest stamps evicted), so a broken gate's message is shown once per hour per kind, not on every tool call. `gate-errors.jsonl` still gets a line for every error | Yes |
| `loop_guard_seen.json` | `loop_guard.py` (Stop) | the same hook | which research-tree states, evaluator drifts and tusoskill run states the loop guard already reported (state fingerprint per key), so each is reported once and an unchanged tusoskill run is not rechecked | No |
| `companions_seen.json` | `companions.py` | the same hook | per-session companion-hook state (`focus_reported`, debounced `PostToolUse` directives, `turn_edits`, and `Stop` fingerprints) | No |
| `loop_guard_hashes.json` | `loop_guard.py` (Stop) | the same hook | size, mtime and sha256 of each frozen evaluator file the Stop hook hashed, so an unchanged file is not read again; a file too big for the Stop budget is kept with no hash | Yes. A missing file is rebuilt at the next Stop: `evaluator_hasher` in `hooks/loop_guard.py` reads a missing or unreadable file as empty. |
| `explore-grants/<session>.json` | gate, on `allow explore` | gate | the session's explore permission, with its scope if bounded | No |
| `explore.log` | gate, `hooks/mode.py` | gate (Stop notice), `verify` (`promote`, `decision_log`) | one line per explore run plus `episode_start`/`episode_end` episode lifecycle markers | No |
| `hints.json` | gate, on `hints on` | gate | the hints switch | No: hint rules are not frozen |
| `off.json` | gate, on `gate off` | gate, `hooks/mode.py` | legacy gate switch; while it exists the gate hooks are silent (`mode explore --repo` is the dual-mode equivalent) | No |
| `mode/<session>.json`, `mode/repo.json` | `hooks/mode.py`, on your `mode explore` / `mode mindful` commands | `hooks/mode.py` and all lifecycle hooks (`gate.py`, `runtime.py`, `antigravity.py`, `guardrails.py`, `companions.py`, `loop_guard.py`, `task_track.py`, `whereami.py`) | active dual-mode state (`lucid-lab.mode.v1`, `schema_version: 1`: `mindful` or `explore`, scope, `episode_id`, optional `plan_scope`, `safety_floor`, `explore_base_head`) | No |
| `goal/<session>.json` | gate on `/goal <condition>`, or `hooks/goal_bridge.py` (`ll goal`) | gate, `hooks/goal_bridge.py` | legacy Claude Code goal pause (no `mode` key) or Antigravity gated `/goal` contract (`mode: "gated"`, `schema_version: 1`, `state`, `owner`, `plan_hash`, caps, `sticky_companion_blockers`, `slurm_watch`) | No |
| `tools.json` | `init --tools` | gate, `verify` | where `scilintr` and an `Rscript` with scilintr are | Yes |
| `models.json` | you (optional) | `hooks/model_tier.py`, `hooks/guardrails.py`, Antigravity workflows | optional model-tier routing (`lucid-lab.models.v1`, `schema_version: 1`) | No |
| `harness.json` | `hooks/harness.py` (`set_harness` on typed `mode harness ...`), `init --harness`, or you (optional) | `hooks/harness.py`, `hooks/guardrails.py`, `hooks/runtime.py`, `hooks/goal_bridge.py`, `init --diagnose` | optional Mindful Flight Controller config (`lucid-lab.harness.v1`, `schema_version: 1`: `autonomy` (`default\|supervised\|airlock`, legacy `profile: "standard"` alias), `enforcement` (`enforce\|shadow`), `parent_model`, `write_scope`, `spawns`, `breakpoints`) | No |
| `spawns.jsonl` | `hooks/guardrails.py` (Antigravity `PostToolUse`) | `hooks/guardrails.py` (`swarm kill` check), `hooks/harness.py`, `hooks/mode.py` | append-only orchestration provenance (`lucid-lab.spawn.v1`, `schema_version: 1`) | No |
| `spawn-reservations.jsonl` | `hooks/harness.py` (PreToolUse) | `hooks/harness.py` (`check_spawn_envelope`) | ephemeral 60 s TTL reservations tracking in-flight parallel spawns against `max_total_spawns` (unmarked; superseded once committed to `spawns.jsonl`) | No |
| `focus/<session>.json` | gate, on your `focus` commands | gate, `track-changes` | which analysis a session declared, with its history (`lucid-lab.focus.v1`) | Yes |
| `resume.json` | `resume_run.py` (`request`, `arm`, `cancel`; the `handoff` skill and its hooks) | `resume_run.py` (Stop and prompt hooks, `status`) | the marker that makes the next session read `HANDOFF.md` first; set by `arm`, fires once in a different session | Yes |
| `tasks/` | the [task tracker](task-tracker.md) hooks | the same hooks | per task its state and evidence log, per session which task it is on, and the `off` switch. Created in any git or Mycelium project, with or without `gate.json`. | No |
| `locks/` | gate, focus | the same writers | write locks | No |
| `review-packets/<digest>/` | `plan-review`'s `review_packet.py prepare` | `review_packet.py preview` and `verify` | the immutable packet, selected attachments and a manifest of hashes | Yes |
| `review-consent/<digest>.json` | gate, on your `send packet` | `review_packet.py verify` | your consent to send one prepared packet (`lucid-lab.review-consent.v1`) | Yes (v1) |
| `track-changes/<analysis>/snapshot.json` | `track_changes.py` | you, `grill` (via `brief.md`), the next `track_changes.py` run (its `reports` headings) | the machine-readable change snapshot (`lucid-lab.track-changes.v1`); `reports` keeps each `reports/*.qmd`'s `##`/`###` headings so the next snapshot can report dropped sections | Yes |
| `track-changes/<analysis>/brief.md`, `report.html` | `track_changes.py` | you, `grill`, `handoff` (as pointers) | the review brief and the offline report | Format yes, wording and layout no |

## `<analysis>/plans/` (the `iterate` tree)

The `iterate` skill's experiment tree lives in the analysis folder, not under `.lucid-lab/`. The loop guard reads it when `loops` is `warn` or `block`.

| Path | Written by | Read by | Holds | 1.x |
|---|---|---|---|---|
| `plans/tree.jsonl` | `tree.py` (`add`, `run`, `answer`, `freeze-evaluator` and the other subcommands) | `tree.py`, the loop guard | the append-only event log of the tree: nodes, runs, answers, the plan and the stop rule. The evaluator freeze is an `evaluator` event in this file (SHA-256 per card and file); no separate hash file exists. | No |

## `provenance/` (in an analysis folder)

Written only by `verify write <hash> --analysis-dir <folder>`, after you confirm. Writing again for the same plan replaces that plan's files and row.

| File | Holds | 1.x |
|---|---|---|
| `plan-<hash>.md` | the frozen plan as approved | Yes |
| `receipts-<hash>.jsonl` | the receipts of that plan's runs | Yes |
| `outputs-<hash>.tsv` | each output's path, time, size, hash, and the run named as its producer with the evidence; a backslash, tab, newline or carriage return in a cell is written as `\\`, `\t`, `\n` or `\r` | Yes |
| `validation-<hash>.json` | the frozen validation binding and each check's outcome; only when the plan has bindings | Yes |
| `verify-<hash>.md` | the verify report | Yes |
| `lint-<hash>.txt` | scilintr output, waivers and what each suppressed | Yes |
| `env-<hash>.txt`, `pip-<hash>.txt` | conda and pip packages of the runs' environments; only when they apply | Yes |
| `rule-envs-<hash>.json` | the per-rule conda environments of a `snakemake --use-conda` run; only when it applies | Yes |
| `evidence-<hash>.json` | the portable evidence handoff (`lucid-lab.evidence-handoff.v1`), checksummed by the completion marker; see [portable evidence handoff](verification-full.md#portable-evidence-handoff) | Yes |
| `PROVENANCE.md` | one row per verified plan | Yes |
| `complete-<hash>.json` | marks a bundle as completely written | Yes |
| `.publish.lock`, `.transactions/` | write lock and the in-flight transaction record | No |

`verify stale`, `verify status`, `verify runs` and `verify refs` read these committed files and need no gate. See [verify](skills/verify.md).

## Written outside both folders

| Path | Written by | Notes |
|---|---|---|
| `.gitignore` | `init` | gains `.lucid-lab/`, `.lucid-lab-artifacts/`, `**/provenance/.publish.lock` and `**/provenance/.transactions/` |
| `HANDOFF.md` (project root) | `handoff` | overwritten each time |
| `todo/<slug>.md`, `todo/TODO_REGISTRY.md` | `ideas`; its triage mode annotates items and sets one status | living-repository todo format |
| `todo/<date>-<slug>.md`, `labbook/` | the [task tracker](task-tracker.md), by default | adds one row per task to `todo/TODO_REGISTRY.md` when `.living/` is present |
| `.living/decisions.md` | `decision-status` | one appended entry, after you confirm |
| `.living/learnings.md` | `harden` | one entry edited, after you confirm |
| the new analysis folder | `new-analysis` | never overwrites |
| `<analysis>/plans/questionnaire-<slug>.md` or `questionnaire-<slug>.md` | `grill questionnaire` | asks before replacing an existing one |
| `.lucid-lab-artifacts/grill-<slug>.json` and `.html` | `grill visual` | replaces the earlier page of that slug and says so; gitignored |

`lucid-coder.yaml` at the project root is lucid-coder's file, written by `/lucid-coder:align`. Lucid Lab only reads it: `new-analysis` (Snakefile interpreters), `grill` (the Environment evidence line) and `init --diagnose`.

See also: [Gate](gate.md), [gate.json](gate-json.md).

## Analysis Journal records

Explicit `track-changes --journal --save-checkpoint` creates only
`<analysis>/journal/checkpoints/<full-digest>.json` and its `.save.lock`, in
addition to the usual generated report paths. Commit these compact observations;
they retain earlier events and verification projections without ignored local
state. A lock is working coordination, not evidence. Checkpoint files are
immutable to the writer, validated on read and reused for unchanged content.
See the [journal schema](https://github.com/mdmanurung/lucid-lab/blob/main/skills/track-changes/references/schema.md#analysis-journal-v1)
for identities, note containment, time semantics, source gaps and limitations.
