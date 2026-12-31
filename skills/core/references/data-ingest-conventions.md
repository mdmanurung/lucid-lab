# Data Ingestion Conventions (`/lucid-lab:core ingest`)

How to import and register new raw datasets into a Lucid Lab living repository (`.living/`). Resolve bundled `skills/` and `network/` paths relative to the Lucid Lab plugin root (two directories above `skills/core/SKILL.md`); keep `data/` and `.living/` paths relative to the user's repository.

## Core Principle: Raw Data Is Immutable

Files in `data/raw/` are **never modified** after initial placement. If raw data has issues, document them in the metadata and create a corrected version in `data/processed/` so you can always trace back to the original source.

## Ingestion Workflow

### 1. Read manifests and check domain conventions

- Read `data/DATA_MANIFEST.md` and inspect `data/raw/` to understand existing datasets.
- Read `.living/conventions/ACTIVE_CONVENTIONS.yaml` to see installed domain packs (`bioinformatics`, `image-analysis`, etc.) that may add required QC metrics or metadata fields.

### 2. Confirm data type, source, and format

- Ask the user if not already clear: what is the data, where did it come from, and what format is it in (CSV, TSV, FASTQ, XLSX, TIFF, JSON, H5AD, FCS, etc.)?
- For large files (too large for git), plan `.gitignore` plus download/checksum documentation (see Large Files below).

### 3. Place raw data

```
data/raw/[dataset-name]/
├── file1.csv
├── file2.csv
└── DATASET_NAME.md    # UPPER_SNAKE_CASE of folder name
```

Each dataset gets its own subdirectory with an `UPPER_SNAKE_CASE.md` documentation file (e.g., `PATIENT_COHORT_2024.md`) noting where the data came from and when. Never modify files in `data/raw/` after placement.

### 4. Create metadata and sample ledger

```
data/metadata/[dataset-name]/
├── schema.yaml         # Column descriptions, types, units
├── provenance.md       # Full source details, acquisition method, contact
├── summary_stats.md    # Row counts, column distributions, missing data summary
├── samples.tsv         # Data with samples: one row per sample (the sample ledger)
└── samples.ledger.json # Which ledger columns are the id, group, replication levels, batches
```

Use `skills/core/templates/schema.yaml`, `skills/core/templates/provenance.md`, and `skills/core/templates/summary_stats.md` as starting points. Required fields: **Source**, **Date acquired**, **Schema/column descriptions (with units)**, **Known issues**, and **Access restrictions**.

**When the data has samples, write a sample ledger.** Write `samples.tsv` with one row per sample (id, group, every replication level coarse-to-fine such as line, derivation, preparation, dish, library, plus crossed batch variables) and `samples.ledger.json` starting from `skills/core/templates/samples.ledger.json` and `samples.tsv`. Point `schema.yaml`'s `sample_ledger:` at the spec, then validate:

```bash
<skill-dir>/../../hooks/llpy <skill-dir>/scripts/data_contract_check.py --ledger data/metadata/[dataset-name]/samples.ledger.json
```

`--ledger` checks unique sample ids, nesting of each level in the one above it, at least two replication units per group, each batch variable against the group, and any declared pairing (including each batch variable against the within-unit contrast, advisory in this release). Fix a block in the ledger or data, or record it as a known issue — never loosen the spec to make it pass. Nested preparation instances belong in `nesting`, calendar batches in `batch`. Analyses start their data contracts from it (`--emit-contract`).

### 5. Update `data/DATA_MANIFEST.md`

Add a new entry using `skills/core/templates/dataset-manifest-entry.yaml` (both YAML block and prose description).

### 6. Log decisions, learnings, and validate structure

- Append ingestion choices (excluded records, format conversions, encoding fixes) to `.living/decisions.md`.
- Append unexpected gotchas to `.living/learnings.md` using `skills/core/templates/learning-entry.md`. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.
- Run the post-action protocol (see `/lucid-lab:core`) and validate repository structure:

```bash
<skill-dir>/../../hooks/llpy <skill-dir>/scripts/validate_structure.py
```

## Processing Conventions

Processed data lives in `data/processed/[dataset-name]/`:
- Document processing steps and provenance (source raw dataset, transformations, parameters) in the dataset's documentation file or processing script.
- Processing tied to a single analysis may live in that analysis's `code/` or `scripts/` folder instead.

## Large Files

For files too large to commit to git:
1. Add them to `.gitignore`.
2. Document download steps, expected size, and SHA256 checksum in the dataset's `UPPER_SNAKE_CASE.md` (and include a download script when possible).

```markdown
# data/raw/large-dataset/LARGE_DATASET.md

## Large Dataset

This dataset is too large for git. To obtain:

1. Download from: https://example.com/data/large-dataset.tar.gz
2. Expected size: 4.2 GB
3. SHA256: abc123...
4. Extract into this directory: `tar xzf large-dataset.tar.gz`
```

## Domain-Specific Validation

Active domain conventions add requirements on top of this workflow:
- **Bioinformatics**: read quality, mapping rates, library complexity QC metrics.
- **Image analysis**: image quality checks, metadata extraction, format validation.

## Manifest Entry Checklist

Before considering ingestion complete:

- [ ] Raw data placed in `data/raw/[dataset-name]/` with `UPPER_SNAKE_CASE.md`
- [ ] Metadata created in `data/metadata/[dataset-name]/` from templates (`schema.yaml`, `provenance.md`, `summary_stats.md`)
- [ ] Data with samples: `samples.tsv` and `samples.ledger.json` written, `schema.yaml` points to `sample_ledger:`, and `data_contract_check.py --ledger` run with no unresolved block
- [ ] Provenance, schema/units, known issues, and access restrictions documented
- [ ] `data/DATA_MANIFEST.md` updated and decisions/learnings logged in `.living/`
- [ ] Large files gitignored with download instructions and SHA256 checksums
- [ ] `validate_structure.py` passed via `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/validate_structure.py`
