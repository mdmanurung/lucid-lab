# Develop a package

Use Lucid Lab to build and iterate on R (`DESCRIPTION`) or Python (`pyproject.toml`) bioinformatics packages without losing validation rigor. When iterating on a package with Lucid Lab skills, follow all five stages, ten tips, four verification & validation levels, three oversight levels, and three release maturity levels from Avila et al. (*PLOS Comput Biol* 2026, [doi:10.1371/journal.pcbi.1015015](https://doi.org/10.1371/journal.pcbi.1015015)).

## Five lifecycle stages (Tips 1–10)

| Stage | Tips | What you do in Lucid Lab |
|---|---|---|
| **1. Foundation** | **1** Prove the gap; **2** Contribute before you create | Search literature, CRAN, Bioconductor, PyPI, Bioconda, nf-core, release histories, and benchmarks (`decision-status research-note`); verify AI package suggestions against primary sources, and repeat the gap search before release. Make *contribute upstream vs. new package* a `user` row in `grill` before `init repo`, contact overlapping maintainers, and declare AI involvement (`verify disclose`). |
| **2. Scope** | **3** Pipeline vs. tool; **4** Match validation & maintenance capacity | Distinguish a one-study pipeline (`new-analysis`) from a reusable package with public seams, strip buried cohort hard-coding (`verify knobs`), and state a **minimum testable scientific claim** (no unmeasured adjectives). Park extras under `## Parked`, assign named maintenance owners, log lock-ins in `.living/decisions.md` or `docs/adr/`, and allow `"no code change necessary"` outcomes (`harden`, `ITERATIONS.md`). |
| **3. Evidence** | **5** Pre-register criteria; **6** Verify & validate (4 levels); **7** Test across intended use | Before `iterate` tunes anything, pre-register all 7 evaluation criteria in `grill`, freeze the evaluator (`freeze-evaluator`), and seal a held-out split by donor/batch/site/study (`"loops": "block"`). Separately report Verification vs. Validation across Levels 1–4 and report **condition-specific performance** rather than averages alone. |
| **4. Rigor** | **8** Verify statistical foundations & dependencies; **9** Human oversight | Match models to the data-generating process, verify official-registry dependencies and install scripts in a clean environment, check citations (`verify report --resolve-citations`), and run sensitivity checks on AI defaults. Treat multi-agent findings (`review`, `plan-review`, `explore` `arena`) as investigative leads for human verification (Oversight Levels A–C). |
| **5. Delivery** | **10** Release evidence, limitations & life-cycle plan | Promote the winner through `grill`, `review`, `freeze`, and `verify`. Require clean-environment CI (install, tests, examples/vignettes), independent third-party reproduction from public docs (`verify crate`, `verify reproduce`), user-doc operational boundaries, named governance leads, and explicit release status (`experimental`, `maintained`, or `deprecated`). |

## Four verification & validation levels (Tips 6–7)

Report **Verification** separately from **Validation** across all four levels:

1. **Level 1 — Unit & seam TDD:** Name the failing test first in `grill` (`/lucid-lab:harden` seam-TDD), with expected values from hand-worked literals—never from the code under test.
2. **Level 2 — Integration, package checks & static lint:** Run `R CMD check` (including examples/vignettes) or `pytest && ruff` (parsed by `iterate`'s `check_summary.py` so `no tests` never passes as green) plus `scilintr`. Audit AI-generated tests so they check claimed behavior and failure modes, not just crash-free execution.
3. **Level 3 — Reference-tool & known-truth parity:** Compare against trusted tools (`edgeR`, `limma`, `DESeq2`, `scanpy`) pinned by version in fixture headers and against simulated ground truth. Simulated data test software functionality under simulator assumptions and cannot substitute for biological validation.
4. **Level 4 — Intended-use biological & software-class validation:** Match validation to the software class (interpretive biological tools using independent experimental/orthogonal/external evidence with LLM biology treated as hypotheses; predictive models using leave-one-study-out or independent cohorts; algorithmic comparators; end-to-end pipelines; DB/infrastructure failure modes), inspect figures, and test biological/technical variation: replication unit (donor vs. cell), shuffled order, missing levels (`NA` or error), edge sizes (single donor, all-zero, empty, low depth, rare populations), sparse/dense parity, reference genome updates (e.g., GRCh38 vs. CHM13), and seeds.

## Three human-oversight & release-maturity levels (Tips 9–10)

- **Human oversight (Tip 9):** Match oversight to consequence: **Oversight Level A** (exploratory/internal prototype via `mode explore` or `/lucid-lab:explore` toy run), **Oversight Level B** (reusable research package with approved `grill` plan, 4-level V&V, clean-env CI, and `/lucid-lab:review`), **Oversight Level C** (published/clinical claim with full domain-expert code and assumption audit, independent cohort validation, third-party reproduction, and frozen `verify` provenance).
- **Release maturity (Tip 10):** Label every release `experimental` (when reproducibility, biological validation, or ongoing support is unestablished), `maintained` (clean-env CI, third-party reproduction, user-doc limitations, and active owners), or `deprecated` (with explicit deprecation criteria communicated upfront).

## Interactive edits vs. bounded iteration

- **Interactive edits (`gate off` / `/goal`):** Type `gate off` (or `/goal <condition>` in Claude Code) when editing package source interactively. `gate on` restores the gate; `.living/` Stop hooks remain independent.
- **Bounded iteration (`iterate`):**
  - `/lucid-lab:iterate package` runs one fixed package check command per `exp/<slug>` branch until your stop rule is met.
  - `/lucid-lab:iterate --mode method` freezes the benchmark card and evaluator before tuning, requires `baseline` and `sanity` nodes, and enforces an iteration floor.
  - `/lucid-lab:iterate engine` hands search to `tusoskill` or `auto-optimize-code` under `/goal`; winners become reportable only after re-running under an approved `grill` plan and `verify`.
- **Track dev copies in analyses (`dev_packages`):** In an analysis repository loading a working copy (`pip install -e`, `devtools::load_all()`), add `{"dev_packages": ["../mypkg"]}` to `.lucid-lab/gate.json` so run receipts and `verify report` record its git commit and dirty state.

## Anti-slop pre-release gate

Before tagging or releasing a reusable package, verify four release-gate items against the [4-layer validation recipe](../validation-recipes.md#the-4-layer-validation-recipe) ([template](https://github.com/mdmanurung/lucid-lab/blob/main/skills/verify/templates/validation_recipe.md)):

1. **Capability-gap justification:** Document what existing CRAN, Bioconductor, PyPI, Bioconda, or nf-core tools cannot do and why creating a new package is justified over contributing upstream.
2. **Scope matched to maintenance capacity:** Keep the public API bounded to the minimum testable scientific claim; park unvalidated extras rather than shipping unsupported features.
3. **All 4 Validation Recipe layers assessed:** Record `pass` or explicit `gap` across Layers 1–4, including Layer 4.4—a minimal runnable quickstart example that completes in `<2 min` on bundled sample data.
4. **Lifecycle governance in `README.md`:** State an explicit lifecycle badge (`experimental`, `maintained`, or `deprecated`), a named maintainer, and explicit deprecation criteria.

## Reference

[iterate](../reference/skills/iterate.md) · [grill](../reference/skills/grill.md) · [review](../reference/skills/review.md) · [verify](../reference/skills/verify.md) · [package-lifecycle.md](https://github.com/mdmanurung/lucid-lab/blob/main/skills/iterate/references/package-lifecycle.md) · [gate.json](../reference/gate-json.md)
