# analyze

Runs computational analyses using registered datasets, installed convention packs, `scilintr` checks, and plot-first evidence rules. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT). Guide: [Full analysis workflow](../../guides/full-workflow.md).

## Synopsis

Invoke with `/lucid-lab:analyze <analysis-name or task>` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:analyze <analysis-name or task>` (Codex).

## Workflow

1. **Orient first.** Reads `ANALYSIS_MANIFEST.md`, `.living/INDEX.md`, `ACTIVE_CONVENTIONS.yaml`, and the target folder's analysis doc.
2. **Plan before the first run.** [grill](grill.md) owns all planning (whether the gate is on or off). `analyze` checks for a `grill` plan covering new work (or a `**Planning**: discussed|skipped` record) and routes unplanned new work to `/lucid-lab:grill` before creating files or running steps.
3. **Check data contracts.** Validates dataset assumptions with [data-contract-check](data-contract-check.md) before fitting models.
4. **Lint and plot first.** Runs `scilintr` after code writes (zero unresolved findings or justified `ANALYSIS_OK[category]: ...` waivers) and cites a saved figure for every conclusion (plot-first evidence in [verify](verify.md)).
5. **Update project records.** Records claim-ledger snapshots (`<!-- claim:C1 -->`), updates `analysis/ANALYSIS_MANIFEST.md`, logs decisions and learnings to `.living/`, and runs `validate_structure.py`.

## Reads

`ANALYSIS_MANIFEST.md`, `.living/INDEX.md`, `.living/decisions.md`, `.living/conventions/`, `.living/claims.json`, `data/DATA_MANIFEST.md`, and the analysis folder's doc, scripts, and outputs.

## Writes

| What | Where | When |
|---|---|---|
| Analysis scripts and outputs | `analysis/<name>/` | During approved or exploratory execution |
| Claim ledger & `.living/` logs | `.living/claims.json`, `.living/decisions.md`, `.living/learnings.md`, `ANALYSIS_MANIFEST.md` | Post-action protocol after significant steps |

## Confirmation

| Step | Kind |
|---|---|
| Blocking covered script runs until an approved `grill` plan names them | Enforced by the approval gate |
| Routing unplanned new work to `/lucid-lab:grill` when the gate is off | The agent's instruction |

## Notes

- When the approval gate is active in `.lucid-lab/gate.json`, `analyze` runs only scripts named in an approved plan (or prefixed with `LUCID_LAB_EXPLORE=1` after `allow explore`).
- For code and statistical review before freezing, run [review](review.md).
