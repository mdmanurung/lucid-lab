# Scientific Visualization & Figure Style Standard

This standard synthesizes **hadley-viz** (data-to-ink integrity and visual stop-and-check), **lucid-coder**'s `figure-style` (publication typography, layout geometry, and deterministic `save_panel()` outputs), **biology-core** (experimental vs. observation units), Wilke's *Fundamentals of Data Visualization*, and Riffomonas DAIJ figure critique.

## 1. Six-Point Pre-Interpretation Stop-and-Check (`hadley-viz`)

Before writing a figure conclusion or caption, inspect the rendered PNG and verify all six points:

1. **Question:** Does the visual directly answer the planned question rather than displaying an incidental summary?
2. **Experimental vs. observation unit:** Does the plot distinguish the experimental/biological replication unit (donor, animal, plate, sample) from the observation unit (cell, read, spot)?
3. **Exact identities without truncation:** Are group labels, contrasts, genes, and sample counts shown verbatim without silent filtering, truncation, or unlabelled exclusions?
4. **Scale and zero handling:** Are linear vs. log scales, axis breaks, and zero baselines explicit (`coord_cartesian()` for zooming so summary stats and fitted lines never drop off-range points)?
5. **Caption biological context:** Does the caption state the organism/tissue, sample size `n`, statistical test, multiplicity family, and what error bars or intervals represent?
6. **Measured vs. derived labels:** Do axes and legends clearly distinguish raw measured quantities from normalized, batch-corrected, or model-derived quantities?

## 2. Publication Geometry, Theme & `save_panel()` (`figure-style`)

- **R stack:** `ggpubr::theme_pubr(base_size = 8)` with `ggplot2`, plus `ComplexHeatmap` for multi-annotation heatmaps.
- **Python stack:** `plotnine` + `plotnine-extra` `theme_classic(base_size = 8)`. Do **not** use `matplotlib` or `seaborn` directly for new figures.
- **Typography (`FONT_PT`):** `8 pt` for axis titles, tick labels, and legends; `6 pt` absolute floor for dense annotations; `10 pt` bold lowercase panel letters (`a`, `b`, `c`).
- **Dimensions (`PAGE_MM`):** `89 mm` single-column width, `183 mm` double-column width.
- **Deterministic export (`save_panel()`):** Every figure script writes `cairo_pdf` + `PNG` + full-precision `source_data/*.tsv` from the exact plotted table so panels are re-renderable without refitting upstream models.

## 3. Global Cross-Plot Rules

- **Consistent palette:** Define one label-keyed, color-blind-safe `categorical_palette()` across all plots in an analysis; unknown labels must raise an error rather than silently falling back to default colors.
- **Dual encoding:** Pair color with shape, line type, or spatial position so categories remain distinguishable in grayscale and for color-vision deficiency.
- **Replication units & sample size:** Show biological replication units (donor/sample points) over summaries and display `(n = k)` under group labels.
- **Statistical brackets:** Use `stat_pwc` adjusted-$p$ brackets that explicitly name the planned test and multiplicity adjustment (never unadjusted post-hoc stars).
- **Zooming:** Always zoom with `coord_cartesian()` rather than `ylim()`/`scale_*_continuous(limits = ...)` so out-of-range observations are not dropped before summary/fit calculation.
- **Missing or untested values:** Give missing, below-LOD, or untested entries a distinct mark or explicit LOD sentinel—**never** encode them as `0`.
- **Zero generative-AI retouching:** Never retouch, inpaint, or regenerate scientific figures with generative AI tools.

## 4. Mandatory Rules Categorized by Plot Type

### PaCMAP, UMAP, t-SNE & spatial maps

- Enforce equal aspect ratio (`coord_fixed()`).
- Remove the panel frame and axis ticks; use short corner arrows (`PaCMAP 1`, `PaCMAP 2` or `UMAP 1`, `UMAP 2`). Spatial maps replace corner arrows with a physical `µm` scale bar.
- State explicitly in the caption that embedding axes are unitless and inter-cluster gaps are not physical distances.
- Rasterize dense point clouds (`ggrastr` / `rasterize = True`); for continuous features, use `viridis` with high values plotted on top (sorted ascending).

### PCA & linear ordinations

- Encode condition and batch with both color and shape.
- Include `% variance explained` on both axis titles (`PC1 (XX.X%)`, `PC2 (YY.Y%)`).
- Draw lines connecting points **only** when points are paired by donor (or repeated-measure unit).

### Boxplots & group comparisons

- Always plot biological replication units (donor/sample points) over summaries:
  - `n < 10`: seeded jittered points + median crossbar (**no box**).
  - `n >= 10`: `geom_boxplot(outlier.shape = NA)` underneath seeded jittered points.
  - Paired designs: paired lines connecting each donor across conditions **without** horizontal jitter.
- Display `(n = k)` under every group label and `stat_pwc` adjusted-$p$ brackets from the planned test.

### Violins & densities

- **Never** use bare violins in results or group-comparison figures (they hide `n` and conceal replication units).
- Restrict violins strictly to per-cell QC metric diagnostics, or overlay donor-level summaries/points explicitly.

### Scatter plots, volcanos & associations

- Label axes with quantity and unit using typeset math ($\log_2$, $-\log_{10}$).
- Draw dashed threshold lines **behind** data points.
- For signed direction in volcanos/contrasts, use blue (down), red (up), and grey (non-significant / rest).
- Handle overplotting progressively: alpha transparency -> rasterization -> `geom_pointdensity()` / hexbin / 2D contours.
- Apply seeded repel labels to the top $N$ features per direction only when requested.
- Never extrapolate fitted lines or confidence bands beyond the observed data range.

### Heatmaps & dot plots

- Signed or centered values ($z$-scores, $\log_2\text{FC}$, correlations) must use a diverging blue–white–red palette centered at `0` with symmetric squished limits (`circlize::colorRamp2(c(-L, 0, L))`).
- Non-negative values (expression, counts, proportions) use `viridis`.
- Include design annotation bars for batch, condition, and cluster.
- State the row/column ordering basis in the caption (clustering distance metric + linkage + biological rationale, or fixed design order).
- Give missing or untested cells a distinct mark (e.g., `na_col`), **never** `0`.
