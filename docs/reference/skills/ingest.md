# ingest

Imports raw files and datasets into a project with immutable raw storage, metadata, sample-ledger validation, and `DATA_MANIFEST.md` updates. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT).

## Synopsis

Invoke with `/lucid-lab:ingest <dataset-or-path>` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:ingest <dataset-or-path>` (Codex).

## Workflow

1. Reads `data/DATA_MANIFEST.md`, existing `data/raw/` subdirectories, and `.living/conventions/ACTIVE_CONVENTIONS.yaml` for domain-specific rules (such as `bioinformatics` or `image-analysis`).
2. Places raw files into `data/raw/<dataset-name>/` with an `UPPER_SNAKE_CASE.md` dataset doc; raw files remain immutable.
3. Writes `schema.yaml`, `provenance.md`, and `summary_stats.md` under `data/metadata/<dataset-name>/`.
4. When the dataset has samples, writes `samples.tsv` and `samples.ledger.json` and runs `data_contract_check.py --ledger` to verify unique sample IDs, nested replication units, and batch/pairing balance.
5. Registers the dataset in `data/DATA_MANIFEST.md` and logs any ingestion choices to `.living/decisions.md`.

## Reads

`data/DATA_MANIFEST.md`, `data/raw/`, `.living/conventions/ACTIVE_CONVENTIONS.yaml`, and the incoming dataset files.

## Writes

| What | Where | When |
|---|---|---|
| Immutable raw files & doc | `data/raw/<dataset-name>/` | On ingest |
| Metadata & sample ledger | `data/metadata/<dataset-name>/` (`schema.yaml`, `provenance.md`, `summary_stats.md`, `samples.tsv`, `samples.ledger.json`) | On ingest |
| Manifest & logs | `data/DATA_MANIFEST.md`, `.living/decisions.md`, `.living/learnings.md` | Post-action protocol |

## Confirmation

| Step | Kind |
|---|---|
| Asking dataset source, format, and large-file handling when unclear | The agent's instruction |
| Refusing invalid sample ledgers instead of loosening specs | Enforced by `data_contract_check.py` |

## Notes

- Use [data-contract-check](data-contract-check.md) to validate analysis-specific assumptions against a sample table or `.h5ad` file during planning.
