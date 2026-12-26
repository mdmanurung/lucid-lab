# goal-run

Runs an approved plan `<hash>` as a bounded `/goal` execution contract on Antigravity, with `L1`–`L4` validation-recipe checks, automatic handoff on completion or cap, and optional SLURM job watching. Never bypasses approval or runs unapproved plans.

## Synopsis

You type this skill; the agent does not start it on its own (`disable-model-invocation: true`).

`/lucid-lab:goal-run <hash>`

Underlying CLI via `hooks/ll goal` (`hooks/goal_bridge.py`):
- `hooks/ll goal start --plan <hash> [--analysis analysis/<name>] [--output <path> ...] [--recipe <path>] [--layers L1] [--max-iter 8] [--max-turn-cont 3] [--slurm-jobs ID,...] [--slurm-cron "*/10 * * * *"]`
- `hooks/ll goal status | check | pause --reason "..." | resume | clear`

## What it does

1. Requires an 8-hex `<hash>` with `.lucid-lab/approvals/<hash>.json` present. Without one, directs the user to `/lucid-lab:grill` and waits for `approve`.
2. Confirms contract bounds before starting: target outputs (seeded from the plan's `Outputs:` line if omitted), validation recipe (`plans/validation_recipe.md` or `validation_recipe.md`) and required layers (default `L1`), iteration caps (`--max-iter` default `8`, hard cap `20`; `--max-turn-cont` default `3`, hard cap `5`), and auto-handoff (default on).
3. Starts the contract in `.lucid-lab/goal/<session>.json` (`"mode": "gated"`). The approval gate stays on throughout.
4. During execution, `PostInvocation` hard-pauses on human gates (`Plan status:` or `Human gate: UNPLANNED_CHOICE|IMPACTFUL_CHOICE|DECISION_REQUIRED`), and `Stop` continues only while declared exit criteria remain open within caps.
5. Optionally registers a bounded, jittered `schedule` watcher for approved SLURM jobs (`IsDaemon: false`, `ExactTiming: false`, `MaxIterations: 10`) rather than shell `sleep` loops.
6. When `ll goal check` exits `0` or an iteration/stall cap triggers, enters `finishing_handoff` and requests a handoff via `resume_run.request_for_session` so the session writes `HANDOFF.md` and arms `ll handoff arm`.

## Reads and writes

Reads `.lucid-lab/approvals/<hash>.json`, `.lucid-lab/gate.json`, `plans/validation_recipe.md` (or `validation_recipe.md`), and declared target outputs. Writes `.lucid-lab/goal/<session>.json` (and `.lucid-lab/resume.json` / `HANDOFF.md` on auto-handoff). Adds zero new keys to `.lucid-lab/gate.json`.

## Default on or off

Off until invoked with an approved plan hash.

## Enforced versus the agent's instruction

**Enforced by the gate and `goal_bridge.py`:** the approval gate stays active; `goal_bridge.py` enforces iteration and turn-continuation hard caps (`20` and `5`), hard-pauses on human-gate markers, and refuses to start without an approved plan record. **The agent's instruction:** confirming optional bounds before starting, keeping SLURM submissions within concurrency limits, and cancelling active watchers via `manage_task` before concluding.
