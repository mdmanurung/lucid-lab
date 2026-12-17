# Verify: Manuscript Audit Mode

Check a manuscript's numbers, provenance links, and citations before release, read-only. Reuses `verify`'s claim-block rules without writing `.living/` or receipts.

## Run

```bash
hooks/mx verify manuscript --manuscript <path> [--repo DIR] [--json]
```

(Or `<skill-dir>/scripts/manuscript_audit.py`.)

## Checks performed

1. **Claims & provenance**: reads `<!-- claims` blocks in the manuscript (`value | file column [row]`), verifying each quoted number against its table/JSON cell and checking that cited outputs exist in committed `provenance/outputs-<hash>.tsv` bundles.
2. **Citations**: checks DOIs, `PMID:`, and `arXiv:` identifiers (offline gaps by default; pass `--resolve-citations [--contact EMAIL]` to verify titles and first authors online).
3. **Explain blocks**: verifies `<!-- explain -->` figure references exist and have recorded producers.

Report `block` and `gap` findings as printed and leave any edits or re-runs to the user or `grill`.
