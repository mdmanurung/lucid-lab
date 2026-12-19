---
name: check-first
description: "Write invariants/known-answer checks before analysis code, prototype on a synthetic toy dataset, and enforce plot-first evidence for conclusions. Agent guidance only; never adds an approval step."
---

# Lucid Lab: Check first

Write the check that would catch a wrong result, watch it fail, then write the step — or prototype a risky branch on synthetic data (`examples/prototype_paired_toy.py`, `references/data-branch.md`, `references/figure-branch.md`), and cite saved, inspected figures for every conclusion. Adapted from Matt Pocock's tdd skill (MIT).

A check here is an invariant or a known-answer test. It never scores the biology. A passing check says the step did what the plan says. It does not say the finding is true, and the report must not claim it.

## When not to use it

- Exploratory looks where nothing is decided yet: use an exploratory run (`allow explore`, see `docs/commands.md`).
- One-off figure polishing.
- Refactoring. It is not part of this loop.

## The loop

1. **Agree the seams.** A seam is what one step hands on: the files in `outputs/<stem>/` and the plan's Validation row. Propose each seam with one line on what a check there catches and what it misses. Write no check at a seam the user has not agreed. Detail: `references/seams-and-slices.md`.
2. **Pick the first slice.** One step, run on a few whole units (donors, batches, plates with all their rows and controls). Never random rows: per-unit steps need all of a unit's rows. Widen only after it passes.
3. **Get the expected value from outside the code.** A hand-computed literal on a toy table, a simulated dataset with known truth, a published value, or a negative control. Never recompute it with the step's own code path, and never copy it from the previous output. Detail: `references/independent-truth.md`.
4. **Red.** Run the check against a wrong or missing step. It must fail. If it passes, the check is blind: fix the check first.
5. **Green.** Write only enough step code to pass. Do not add features the check does not ask for.
6. **Widen.** Run the step on the full data. The check stays; add the next slice's check. Write one check per slice, after seeing the shape of the data it will meet, never all checks up front.

## Audit methods, APIs, and dependencies first

Before writing checks or analysis code (see [../core/references/scientific-rigor.md](../core/references/scientific-rigor.md)):
- Verify proposed library APIs, statistical formulas, parameter defaults, version constraints, and licenses against local envs and primary docs; flag any unverified item as `gap` on the `card`.
- Check donor/group split boundaries against data leakage (no full-data preprocessing before splits) and confirm metrics/thresholds are locked before optimization.
- Enforce **Five Safes** least-privilege boundaries (no unredacted identifiers, raw exports, or widened permissions).

## Which checks fit when there is no metric

Use invariants and sanity checks, not performance targets:

- metadata and matrix align by name (identity, not order)
- counts are conserved per donor through each filter
- contrast sign: the group you call "treated" is the numerator
- no batch aliasing: the contrast is not nested in batch
- a negative control stays null (a permuted label gives no signal)
- replicate agreement: donors give the same direction where the plan expects it

## Where checks go

- A check is a plan row. Put it in the grill Validation column and, for a frozen check, in a `validation-bindings` block (`docs/advanced.md`, Validation bindings). Recipes R1 to R4 in `docs/validation-recipes.md` cover the common ones. A paired-contrast check has no recipe yet; use the toy-table pattern in `references/independent-truth.md`.
- A check file lives outside `analysis/**` and `nbs/**` (the gated paths), for example `checks/<stem>/`. Pin it under `test_paths` so approval freezes the expected values.
- A check that needs an expected value or tolerance the user did not approve is an impactful choice: stop and ask. A tolerance that decides pass or fail can change a conclusion.
- Write a check's result to a JSON file with `status` `passed` or `failed`. A check that cannot run writes `unsupported` and exits 0.

## Anti-patterns

- **Tautological:** the expected value comes from the same code path, or from last run's output. It passes by construction.
- **Method-coupled:** the check breaks when the method is swapped for an equivalent one (a different normalization that gives the same ranking). Check the property, not the intermediate object.
- **Horizontal slicing:** all checks written before any real data shape is seen. They test imagined data.

## Example

`examples/` holds a runnable known-answer check of a paired difference, with one wrong and one correct implementation. Run `<skill-dir>/../../hooks/llpy <skill-dir>/examples/paired_check.py wrong` (exit 1) and `... right` (exit 0).

## Prototype mode (synthetic toy run)

Before investing in a risky branch (`references/data-branch.md`, `references/figure-branch.md`), run an explicit synthetic toy prototype (`examples/prototype_paired_toy.py`). Adapted from Matt Pocock's prototype skill (MIT). Print state after each action, flag impactful choices as `[human-stated]`/`user`, and never reuse prototype code/outputs as real results without a grill plan.

## Package verification vs. biological validation

During package iteration ([../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md), Tip 6), seam checks and synthetic toy prototypes establish **Levels 1–3 verification and functional behavior**, never **Level 4 biological validity** (simulated data cannot substitute for real biological complexity). Always inspect AI-written tests so they assert independent expectations and failure modes rather than crash-free execution.

## Plot-first evidence

Every analysis conclusion cites the saved, inspected figure that supports it (`outputs/` or `outputs/NN_name/`), or an explicit `table fallback: <reason>` when no plot fits (identifiers, counts). Follow [../core/references/visualization-style.md](../core/references/visualization-style.md) (plot-category rules: `PaCMAP`, `PCA`, `boxplots`, `violins`, `scatter`, `heatmaps`) and [../core/references/workflow-guide.md](../core/references/workflow-guide.md) (`{targets}` store vs. `format = "file"`). Inspect rendered images before interpreting, keep `<!-- explain -->` blocks (`number | factor | figure path`), and where neither figure nor table fallback exists write `unsupported: no inspected figure` at the end of the conclusion, before its fact tag so the tag still ends the line, in the same document.

## Explain the number

Under each headline number, the report names what moves it, one `<!-- explain -->` line per factor (`number | factor | figure path`). It also states the external arbiter and the result that would change the decision, both as the plan row recorded them. A factor with no figure is `unsupported: no inspected figure`.

A marker stays as written in the record (the analysis doc and the report `.qmd`). A draft deliverable (manuscript, letter, slide text) shows the gap inline as `[EVIDENCE NEEDED]`. Clean or final text carries no brackets: list each marker after the text with the sentence it belongs to.
