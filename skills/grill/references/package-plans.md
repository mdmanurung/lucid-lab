# Package plans: lifecycle, seams, 4-level V&V, and independent expectations

Use this file when the task creates, wraps, or changes a bioinformatics package or reusable tool: the repository has a `DESCRIPTION` (R) or a `pyproject.toml` or `setup.cfg` with a package folder (Python), or turns analysis scripts into a package. It adds rows and checks to the plan, never questions beyond the cap. It does not run tests or write code; grill stays read-only. For iterative development, follow all five stages, ten tips, four V&V levels, three oversight levels, and three release maturity levels in [package-lifecycle.md](../../iterate/references/package-lifecycle.md) (Avila et al. 2026, `doi:10.1371/journal.pcbi.1015015`).

## Foundation and Scope (Stages 1–2, Tips 1–4)

- **Prove the gap (Tip 1):** Search literature, CRAN, Bioconductor, PyPI, Bioconda, nf-core, release histories, and benchmarks; verify every AI-suggested package against primary sources, cite limitations of existing tools under `Evidence`, and plan to repeat the gap search before release.
- **Contribute vs. create (Tip 2):** Prioritize extending an existing package and contacting maintainers for collaboration/consolidation; when an existing tool covers most of the need, make *"contribute/extend upstream vs. create new module/package"* a `user` question. Upstream AI-assisted contributions must follow maintainer AI policies and declare AI involvement (`verify disclose`).
- **Pipeline vs. tool & minimum testable claim (Tip 3):** Confirm whether the target is a one-study pipeline (`new-analysis`) or a reusable package with public seams. Strip buried cohort-specific normalizations, thresholds, and group definitions (`<skill-dir>/../../hooks/ll verify knobs` + `inherited:` rows). State a **minimum testable scientific claim** with measurable criteria (never unmeasured adjectives such as *powerful*, *comprehensive*, or *user-friendly*).
- **Defensible scope & maintenance (Tip 4):** Keep features within what can be validated and maintained; assign named owners for validation, documentation, user support, and dependency updates; put AI-suggested extras under `## Parked` with a return condition; explicitly allow `"no code change necessary"` outcomes in maintenance triage.

## Seams

A seam is the public function or method a test calls: an exported R function, or a name in the Python package's public API. Each plan row that changes behaviour names its seam in Choice, for example `aggregate_pseudobulk(): sums counts per donor x cell type`. Prefer an existing seam over a new one, and the highest seam that shows the behaviour. If the right seam is unclear and the user owns the interface, it is one `user` question; otherwise it is a `default:` row naming the seam.

## Evidence: four verification & validation levels (Stage 3, Tips 5–7)

Pre-register all seven evaluation elements (intended use, test datasets, function-matched metrics, comparators/baselines, computational resources, exclusion criteria, parameter-selection procedures) and partition a **sealed held-out split** by donor, batch, site, or study before `iterate` tunes anything (Tip 5). **Separately report Verification and Validation** across all four levels (Tip 6):

1. **Level 1 — Unit & seam test-first rows:** Each behaviour row's Validation cell names the test that fails before the change and passes after it, by path: `tests/testthat/test-pseudobulk.R: fails until sums match the hand-computed 2x3 table`. One test per row, written before the code (`devtools::test()`, `testthat::test_file()`, `pytest`). Put the test file on `Outputs:`, and put user-approved acceptance checks in `<!-- validation-bindings -->` ([run-plans.md](run-plans.md)).
2. **Level 2 — Integration, static checks, regression & package check:** Require full package check (`R CMD check` including examples/vignettes, or `pytest && ruff`) plus `scilintr` and code review. Neither successful execution nor high coverage proves correctness; audit AI-generated tests so they test claimed behavior and failure modes rather than crash-free execution.
3. **Level 3 — Independent expectations (reference tools & simulated truth):** An expected value never comes from the code under test, or from recomputing it the same way (`expect_equal(f(x), sum(x))` when `f` is `sum`). Simulated data test functionality under simulator assumptions and cannot substitute for biological validation. Name the source in Validation:
   - a literal worked out by hand on a toy input small enough to check on paper;
   - a published worked example (a vignette, a paper's table), cited by DOI or URL;
   - a reference tool's output on the same toy data (edgeR, limma, DESeq2, scanpy), saved as a fixture with the tool's name and version in the fixture's header.
4. **Level 4 — Intended-use biological & operating-envelope validation:** Match validation to the software class (interpretive biological tools using independent experimental/orthogonal/external evidence with LLM biology treated as hypotheses; predictive models using independent cohorts or leave-one-study-out splits; algorithmic comparators; end-to-end pipelines; DB/infrastructure failure modes), inspect diagnostic figures, and walk the operating-condition checklist (Tip 7), reporting **condition-specific performance** rather than averages alone:
   - **Unit of replication:** a donor-level function gives one value per donor, not per cell.
   - **Order:** shuffle samples, cells or genes in the input; the result follows the names, not the positions.
   - **Missing levels:** a group, donor or cell type absent from one sample gives `NA` or an error, never a silent zero or a dropped row.
   - **Edge sizes:** one donor, one group, a gene with all-zero counts, an empty input, low sequencing depth, rare cell populations.
   - **Representations & references:** sparse and dense matrices, or a `SummarizedExperiment` and its count matrix, give the same answer; test across reference genome/annotation updates (e.g., GRCh38 vs. CHM13), OS/hardware setups, and dependency updates.
   - **Seeds:** a stochastic function takes its seed as an argument, and two runs with one seed agree.

## Reproducible tests

Toy data are small, committed under `tests/`, and built by a script kept beside them. Tests read no network and no file outside the repository. A fixture made by another tool records that tool's version. A change to exported behaviour names its `NEWS.md` or `CHANGELOG.md` line and version bump as a plan row.

## Rigor and Delivery readiness (Stages 4–5, Tips 8–10)

- **Foundations, dependencies & sensitivity (Tip 8):** Confirm the statistical model matches the data-generating process, verify dependencies against official registries with pinned versions, inspect install scripts for security/transitive risks, test in a clean environment, resolve primary citations (`<skill-dir>/../../hooks/ll verify report <hash> --resolve-citations`), and plan sensitivity checks for AI-suggested thresholds, normalizations, and defaults.
- **Human oversight (Tip 9):** Match oversight to consequence (**Oversight Level A** exploratory prototype, **Oversight Level B** reusable research package, **Oversight Level C** published/clinical claim). Treat AI review findings as investigative leads, never conclusive proof; keep design choices, thresholds, `approve`, and `freeze` with human experts (`user` rows).
- **Decisions worth an ADR (Tip 4/10):** Exported API shape, the main data container (`SummarizedExperiment`, `SingleCellExperiment`, `AnnData`), S3 versus S4 classes, and a new hard dependency carry lock-in. They qualify when the three tests in [brief-format.md](brief-format.md) "Decisions to record" all hold.
- **Release checklist (Tip 10):** Include clean-environment CI (install, tests, and examples/vignettes), transparent benchmarks, independent third-party reproduction from public docs, user-documentation operational boundaries (tested organisms, platforms, reference versions, input ranges, failure modes, unsupported uses), named governance leads, and explicit release maturity status (`experimental`, `maintained`, or `deprecated`) with deprecation criteria.

## An analysis that uses a package in development

When an analysis loads the package from a working copy (`pip install -e`, `devtools::load_all()`), list that copy in `gate.json`'s `dev_packages`, so each run receipt records the package's commit and whether it had uncommitted changes, and `verify report` lists them.
