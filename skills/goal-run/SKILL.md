---
name: goal-run
disable-model-invocation: true
description: "Run an approved plan hash as a bounded /goal contract with L1-L4 checks, auto-handoff, and optional SLURM watch. Never bypasses approval or runs unapproved plans."
---

# Lucid Lab: Goal run

Turn an approved plan `<hash>` into a bounded `/goal` execution contract on Antigravity. The gate stays **on**: `PostInvocation` hard-pauses at human gates (`Plan status:` or `Human gate:`), `Stop` continues only while declared exit criteria remain open inside caps, and `finishing_handoff` arms `HANDOFF.md` once when done or blocked.

## 1. Verify an approved plan hash

Require an 8-hex `<hash>` with `.lucid-lab/approvals/<hash>.json` present. If none exists, send the user to `/lucid-lab:grill` and wait for `approve`. Never invent a hash or add `LUCID_LAB_EXPLORE=1` unrequested.

## 2. Confirm contract bounds

Confirm with the user before starting:
- **Target outputs** (auto-seeded from the plan's `Outputs:` line if omitted).
- **Validation recipe** (`plans/validation_recipe.md` or `validation_recipe.md`) and `required_layers` (default `L1`; ask before adding `L2`–`L4` hand-check layers).
- **Caps**: `--max-iter` (default `8`, hard cap `20`), `--max-turn-cont` (default `3`, hard cap `5`), and auto-handoff (default on).

## 3. Start the contract

```bash
<skill-dir>/../../hooks/ll goal start --plan <hash> [--analysis analysis/<name>] [--output <path> ...] [--recipe <path>] [--layers L1] [--max-iter 8] [--max-turn-cont 3] [--slurm-jobs ID,...] [--slurm-cron "*/10 * * * *"]
```

Use `<skill-dir>/../../hooks/ll goal status`, `<skill-dir>/../../hooks/ll goal check`, `<skill-dir>/../../hooks/ll goal pause --reason "..."`, `<skill-dir>/../../hooks/ll goal resume`, or `<skill-dir>/../../hooks/ll goal clear` to inspect or manage state.

## 4. Execute within the approved plan

- Run only approved steps and resolve open `target_outputs`, `L1`–`L4` checks, `scilintr` findings, `loop_guard`, and blocking companion flags.
- If a fix requires an unplanned impactful choice, **stop immediately** and emit `Human gate: UNPLANNED_CHOICE — <one-line choice>` so `PostInvocation` terminates and hands back to the user.
- Never edit frozen evaluator files or mark `validation_recipe.md` rows `pass` without backing receipts/evidence.

## 5. Optional SLURM watcher

- Before submitting approved `sbatch` jobs, check active tasks (`squeue -u "$USER" -h -t RUNNING -r | wc -l`). Never submit additional SLURM jobs while total running jobs `> 10` without explicit user override.
- Register a bounded, jittered `schedule` watcher (`CronExpression: "*/10 * * * *"`, `IsDaemon: false`, `ExactTiming: false`, `MaxIterations: 10`), never shell `sleep` loops. Keep watcher prompts read-only (`squeue`/`sacct`) or scoped to already-approved steps. Cancel active watchers via `manage_task` before concluding.

## 6. Finish or block with auto-handoff

When `ll goal check` exits `0` (or iteration/stall cap triggers), the bridge enters `finishing_handoff` and requests a handoff via `resume_run.request_for_session`. Write `HANDOFF.md` (with `## Next action`, plan `<hash>`, open `L1`–`L4` gaps, and SLURM job IDs if any) and run `<skill-dir>/../../hooks/ll handoff arm`.
