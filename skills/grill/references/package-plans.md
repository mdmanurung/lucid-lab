# Package plans: lifecycle, seams, 4-level V&V, and independent expectations

Use this file when the task creates or changes a bioinformatics package: the repository has a `DESCRIPTION` (R) or a `pyproject.toml` or `setup.cfg` with a package folder (Python). It adds rows and checks to the plan, never questions beyond the cap. It does not run tests or write code; grill stays read-only. For iterative development, follow the five stages and ten tips in [package-lifecycle.md](../../iterate/references/package-lifecycle.md) (Avila et al. 2026, `doi:10.1371/journal.pcbi.1015015`).

## Foundation and Scope (Stages 1–2, Tips 1–4)

- **Prove the gap (Tip 1):** Cite existing CRAN/Bioconductor/PyPI/Bioconda/nf-core tools and benchmarks under `Evidence` before planning new implementation.
- **Contribute vs. create (Tip 2):** When an existing tool covers most of the need, make *"contribute/extend upstream vs. create new module/package"* a `user` question.
- **Pipeline vs. tool (Tip 3) & defensible scope (Tip 4):** Confirm whether the target is a one-study pipeline (`new-analysis`) or a reusable package with public seams. Keep features within what can be validated and maintained; put AI-suggested extras under `## Parked` with a return condition.

## Seams

A seam is the public function or method a test calls: an exported R function, or a name in the Python package's public API. Each plan row that changes behaviour names its seam in Choice, for example `aggregate_pseudobulk(): sums counts per donor x cell type`. Prefer an existing seam over a new one, and the highest seam that shows the behaviour. If the right seam is unclear and the user owns the interface, it is one `user` question; otherwise it is a `default:` row naming the seam.

## Evidence: four verification & validation levels (Stage 3, Tips 5–7)

1. **Level 1 — Unit & seam test-first rows:** Each behaviour row's Validation cell names the test that fails before the change and passes after it, by path: `tests/testthat/test-pseudobulk.R: fails until sums match the hand-computed 2x3 table`. One test per row, written before the code (`devtools::test()`, `testthat::test_file()`, `pytest`). Put the test file on `Outputs:`, and put user-approved acceptance checks in `<!-- validation-bindings -->` ([run-plans.md](run-plans.md)).
2. **Level 2 — Integration, static checks & package check:** Require full package check (`R CMD check` / `pytest && ruff`) plus `scilintr`, and audit AI-generated tests so they test claimed behavior and failure modes rather than crash-free execution.
3. **Level 3 — Independent expectations (reference tools & known truth):** An expected value never comes from the code under test, or from recomputing it the same way (`expect_equal(f(x), sum(x))` when `f` is `sum`). Name its source in Validation:
   - a literal worked out by hand on a toy input small enough to check on paper;
   - a published worked example (a vignette, a paper's table), cited by DOI or URL;
   - a reference tool's output on the same toy data (edgeR, limma, DESeq2, scanpy), saved as a fixture with the tool's name and version in the fixture's header.
4. **Level 4 — Intended-use biological & operating-envelope tests:** Before optimization (`iterate`), pre-register criteria and partition a sealed held-out split by donor/batch/study (Tip 5). Evaluate on realistic biological datasets with inspected figures, and walk the operating-condition checklist (Tip 7):
   - **Unit of replication:** a donor-level function gives one value per donor, not per cell.
   - **Order:** shuffle samples, cells or genes in the input; the result follows the names, not the positions.
   - **Missing levels:** a group, donor or cell type absent from one sample gives `NA` or an error, never a silent zero or a dropped row.
   - **Edge sizes:** one donor, one group, a gene with all-zero counts, an empty input.
   - **Representations:** a sparse and a dense matrix, or a `SummarizedExperiment` and its count matrix, give the same answer.
   - **Seeds:** a stochastic function takes its seed as an argument, and two runs with one seed agree.

## Reproducible tests

Toy data are small, committed under `tests/`, and built by a script kept beside them. Tests read no network and no file outside the repository. A fixture made by another tool records that tool's version. A change to exported behaviour names its `NEWS.md` or `CHANGELOG.md` line and version bump as a plan row.

## Rigor and Delivery readiness (Stages 4–5, Tips 8–10)

- **Foundations & dependencies (Tip 8):** Check distributional assumptions, dependency licenses/security, and citation validity (`/lucid-lab:review`, `verify --resolve-citations`).
- **Human oversight (Tip 9):** Keep design choices, thresholds, and approvals with human experts (`user` rows, `approve`, `freeze`).
- **Decisions worth an ADR (Tip 4/10):** Exported API shape, the main data container (`SummarizedExperiment`, `SingleCellExperiment`, `AnnData`), S3 versus S4 classes, and a new hard dependency carry lock-in. They qualify when the three tests in [brief-format.md](brief-format.md) "Decisions to record" all hold.
- **Release checklist (Tip 10):** Include reproducible CI/environment locks, transparent benchmarks, documented limitations and unsupported inputs, maintenance/governance ownership, and explicit deprecation or experimental-status criteria.

## An analysis that uses a package in development

When an analysis loads the package from a working copy (`pip install -e`, `devtools::load_all()`), list that copy in `gate.json`'s `dev_packages`, so each run receipt records the package's commit and whether it had uncommitted changes, and `verify report` lists them.
