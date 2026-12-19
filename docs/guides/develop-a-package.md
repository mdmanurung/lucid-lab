# Develop a package

Use Lucid Lab to build and iterate on R (`DESCRIPTION`) or Python (`pyproject.toml`) bioinformatics packages without losing validation rigor. When iterating on a package with Lucid Lab skills, follow the five lifecycle stages and ten tips from Avila et al. (*PLOS Comput Biol* 2026, [doi:10.1371/journal.pcbi.1015015](https://doi.org/10.1371/journal.pcbi.1015015)).

## Five lifecycle stages (Tips 1–10)

| Stage | Tips | What you do in Lucid Lab |
|---|---|---|
| **1. Foundation** | **1** Prove the gap; **2** Contribute before you create | Search literature, CRAN, Bioconductor, PyPI, Bioconda, and nf-core first (`decision-status research-note`). Make *contribute upstream vs. new package* a `user` row in `grill`. |
| **2. Scope** | **3** Pipeline vs. tool; **4** Match validation & maintenance capacity | Decide in `grill` whether the work is a study pipeline (`new-analysis`) or a reusable package with public seams. Park extras under `## Parked`; log API/container lock-ins in `.living/decisions.md` or `docs/adr/`. |
| **3. Evidence** | **5** Pre-register criteria; **6** Verify & validate (4 levels); **7** Test across intended use | Before `iterate` tunes anything, approve the 5+ `user` rows, freeze the evaluator (`freeze-evaluator`), and seal a held-out split by donor/batch/study (`"loops": "block"`). Walk all 4 levels below and test operating-condition variation. |
| **4. Rigor** | **8** Verify statistical foundations & dependencies; **9** Human oversight | Audit models, assumptions, dependencies, licenses, and citations with `/lucid-lab:review` and `verify --resolve-citations`. Keep design choices, `approve`, and `freeze` with human experts. |
| **5. Delivery** | **10** Release evidence, limitations & life-cycle plan | Promote the winner through `grill`, `review`, `freeze`, and `verify`. Publish CI/environment locks, benchmarks, documented limitations, maintenance governance, and deprecation/experimental criteria. |

## Four verification and validation levels (Tip 6 & Tip 7)

1. **Level 1 — Unit & seam TDD:** Name the failing test first in `grill` (`check-first`), with expected values from hand-worked literals—never from the code under test.
2. **Level 2 — Package checks & static lint:** Run `R CMD check` / `pytest && ruff` (parsed by `iterate`'s `check_summary.py` so `no tests` never passes as green) plus `scilintr`. Audit AI-generated tests so they check claimed behavior and failure modes, not just crash-free execution.
3. **Level 3 — Reference-tool & known-truth parity:** Compare against trusted tools (`edgeR`, `limma`, `DESeq2`, `scanpy`) pinned by version in fixture headers and against simulated ground truth.
4. **Level 4 — Intended-use biological & envelope tests:** Validate on realistic biological datasets with inspected figures, and test replication unit (donor vs. cell), shuffled order, missing levels (`NA` or error), edge sizes (single donor, all-zero, empty), sparse/dense parity, and seeds.

## Interactive edits vs. gated iteration

- **Interactive edits (`gate off` / `/goal`):** Type `gate off` (or `/goal <condition>` in Claude Code) when editing package source interactively. `gate on` restores the gate; `.living/` Stop hooks remain independent.
- **Bounded iteration (`iterate`):**
  - `/lucid-lab:iterate package` runs one fixed package check command per `exp/<slug>` branch until your stop rule is met.
  - `/lucid-lab:iterate --mode method` freezes the benchmark card and evaluator before tuning, requires `baseline` and `sanity` nodes, and enforces an iteration floor.
  - `/lucid-lab:iterate engine` hands search to `tusoskill` or `auto-optimize-code` under `/goal`; winners become reportable only after re-running under an approved `grill` plan and `verify`.
- **Track dev copies in analyses (`dev_packages`):** In an analysis repository loading a working copy (`pip install -e`, `devtools::load_all()`), add `{"dev_packages": ["../mypkg"]}` to `.lucid-lab/gate.json` so run receipts and `verify report` record its git commit and dirty state.

## Reference

[iterate](../reference/skills/iterate.md) · [grill](../reference/skills/grill.md) · [review](../reference/skills/review.md) · [package-lifecycle.md](https://github.com/mdmanurung/lucid-lab/blob/main/skills/iterate/references/package-lifecycle.md) · [gate.json](../reference/gate-json.md)
