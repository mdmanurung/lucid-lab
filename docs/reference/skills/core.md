# core

Initializes and maintains the `.living/` project memory layer for decisions, learnings, findings, convention packs, and data lineage. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT). Guide: [Living repositories and plain repositories](../../guides/with-mycelium-or-plain-repo.md).

## Synopsis

Invoke with `/lucid-lab:core [mode]` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:core [mode]` (Codex). Helper scripts run through `hooks/llpy <skill-dir>/scripts/<script>.py` from the plugin root.

## Modes

| Mode | Purpose | Notes |
|---|---|---|
| `living-init` | Scaffold `.living/`, `MYCELIUM.md`, `CLAUDE.md`, `AGENTS.md`, manifests, core convention packs (`robust-analysis`, `report-generator`, `idea-generator`), linter/workflow config, and `.living/claims.json` | Also answers to `init`; asks before writing `.claude/settings.local.json` hooks. |
| `install-convention` | Copy a domain pack from `network/conventions/` into `.living/conventions/` and register it in `ACTIVE_CONVENTIONS.yaml` | Never hand-edit `ACTIVE_CONVENTIONS.yaml`. |
| `crystallize` | Surface recurring patterns (3+ entries) from `.living/learnings.md` and `.living/decisions.md` and draft local conventions | Uses `detect_recurrence.py`. |
| `crystallize-findings` | Extract empirical findings from `.living/log/`, gate via `.living/claims.json`, and update `.living/findings/FINDINGS_REGISTRY.md` | Never crystallizes `open` or `retracted` claims. |
| `recall` | Targeted lookup of `.living/learnings.md` and `.living/decisions.md` by `--tag`, `--term`, `--id`, or `--since` | Avoids whole-file reads of large logs. |
| `contribute` | Package a local `.living/generated-conventions/<name>/` into an anonymized convention pack | Writes only inside the repository. |
| `file-issue` | Draft a structured convention-gap or improvement report | Read-only draft until confirmed. |
| `knowledge-init` | Populate `~/.mycelium/knowledge/` and rebuild `.living/INDEX.md` | Idempotent. |
| `ingest`, `transfer`, `migrate`, `decision-status`, `todo-idea` | Delegate to the dedicated owning skill (`ingest`, `transfer`, `init` migrate, `decision-status`, `ideas`) | `migrate` runs `--dry-run` first and writes only on confirmation. |

## Reads

`.living/INDEX.md`, `.living/decisions.md`, `.living/learnings.md`, `.living/claims.json`, `.living/conventions/ACTIVE_CONVENTIONS.yaml`, `network/conventions/`, and project manifests (`ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, `ALGORITHM_MANIFEST.md`, `REFERENCE_MANIFEST.md`).

## Writes

| What | Where | When |
|---|---|---|
| Living-repo scaffold | `.living/`, `MYCELIUM.md`, `CLAUDE.md`, `AGENTS.md`, manifests, `todo/` | `living-init` after you confirm |
| Convention packs | `.living/conventions/<name>/`, `ACTIVE_CONVENTIONS.yaml` | `install-convention` |
| Findings & conventions | `.living/findings/`, `.living/generated-conventions/` | `crystallize`, `crystallize-findings` |

## Confirmation

| Step | Kind |
|---|---|
| Asking before writing hooks into `.claude/settings.local.json` (`living-init`) | The agent's instruction |
| Running `hooks/ll migrate --dry-run` before writing (`migrate` mode) | The agent's instruction |
| Gating `crystallize-findings` against `.living/claims.json` status | Enforced by `claim_ledger.py` |

## Notes

- Everything in Lucid Lab's planning, approval gate, and verification loop works without running `core living-init`.
- `init --diagnose` and `init` gate mode are separate from `core living-init`; see [init](init.md).
- Scientific rigor rules (the EDA firewall, `artifact_class` separation, Five Safes, and deterministic provenance) live in [scientific-rigor.md](https://github.com/mdmanurung/lucid-lab/blob/main/skills/core/references/scientific-rigor.md).
