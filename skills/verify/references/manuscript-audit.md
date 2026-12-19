# Verify: Manuscript Audit Mode

Check a manuscript's declared figures and tables before release. It reads a contract (`analysis/<name>/config/manuscript_checks.json`, written by `new-analysis --panels`). It does not read the manuscript text, and it writes no `.living/` or receipts.

## Run

```bash
<skill-dir>/../../hooks/ll verify manuscript --config analysis/<name>/config/manuscript_checks.json [--root DIR] [--result-json PATH]
```

`--config` is required and is relative to `--root` (default: the current folder). Exit 0 is pass, 1 a usage error, 2 a failed contract, 3 a gap.

## Checks performed

1. **Figures**: each script, source-data table and output exists, and the source data has the declared plotting columns.
2. **Tables**: each declared table has its columns and unique keys, plus any finite, non-negative integer and ratio rules.
3. **Figure map**: the declared map has one row per figure id.

It does not check claims or citations. For those, run `<skill-dir>/../../hooks/ll verify report <hash> --claims <doc> --resolve-citations` against the approved plan.

Report `block` and `gap` findings as printed and leave any edits or re-runs to the user or `grill`.
