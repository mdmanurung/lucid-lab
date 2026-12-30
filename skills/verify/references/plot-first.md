# Plot-First Evidence & Explaining Numbers

Single source for Lucid Lab's plot-first citation rules and `<!-- explain -->` blocks across `grill`, `new-analysis`, `analyze`, `iterate`, `report`, and `verify`.

## Plot-first evidence

Every analysis conclusion cites the saved, inspected figure that supports it (`outputs/` or `outputs/NN_name/`), or an explicit `table fallback: <reason>` when no plot fits (identifiers, counts).

- Follow [visualization-style.md](../../core/references/visualization-style.md) (plot-category rules: `PaCMAP`, `PCA`, `boxplots`, `violins`, `scatter`, `heatmaps`) and [workflow-guide.md](../../core/references/workflow-guide.md) (`{targets}` store vs. `format = "file"`).
- Open and visually inspect every rendered image before interpreting it; verify the figure matches the claimed direction, sample/donor counts, and scales.
- Cite the figure link inside the conclusion sentence, name the panel as a separate word, and keep the `[agent-derived: ...]` fact tag at the end of the line.
- Where neither an inspected figure nor a justified table fallback exists, write `unsupported: no inspected figure` at the end of the conclusion, before its fact tag so the tag still ends the line, in the same document. That marker is reported as a `gap` on every surface.

## Explain the number (`<!-- explain -->`)

Under each headline number in the analysis doc and report, name what drives or moves it using one `<!-- explain -->` line per factor (`number | factor | figure path`):

```markdown
<!-- explain
+1.4 log2FC | donor baseline shift | outputs/03_show/figures/03_donor_shift.png
+1.4 log2FC | batch timing | unsupported: no inspected figure
-->
```

Also state the **external arbiter** (what besides the agent or user would show the result right, such as a held-out cohort, positive control, or orthogonal assay) and the **result that would change the decision** (with the noise floor), matching what the approved `grill` plan row recorded. A factor with no inspected figure stays `unsupported: no inspected figure`. `verify report` checks each `<!-- explain -->` figure path against matched runs; explore-origin figures block.

## Record vs. deliverable markers

- **In the record** (the analysis doc and `reports/<name>.qmd`): keep markers verbatim (`unsupported: no inspected figure`, `source data missing`).
- **In a draft deliverable** (manuscript, letter, slide text): show each gap inline as `[EVIDENCE NEEDED]`.
- **In clean or final text**: carry no inline brackets; list each unresolved marker after the text with the sentence it belongs to.
