# Package development lifecycle (Avila et al. 2026)

Apply this lifecycle whenever creating, wrapping, or iterating on R (`DESCRIPTION`) or Python (`pyproject.toml`, `setup.cfg`) bioinformatics packages or reusable scientific tools with Lucid Lab skills. Adapted from Avila JP et al. (2026) *"Ten quick tips for releasing trustworthy bioinformatics tools built with artificial intelligence"*, *PLOS Computational Biology* 22(12): e1015015 (`https://doi.org/10.1371/journal.pcbi.1015015`) to prevent *computational biology slop* (tools released without adequate evidence of need, validity, added value, limitations, or continuity).

## 1. Foundation (before writing code)

- **Tip 1 — Prove the gap before building:** Search scientific literature, software registries (Bioconductor, Bioconda, nf-core, CRAN, PyPI), repositories, documentation, **release histories**, and **benchmark studies** before writing code (`/lucid-lab:decision-status` `research-note` or `/lucid-lab:grill` retrieval).
  - *Verify AI package suggestions against original sources:* LLMs produce plausible yet erroneous or fabricated package recommendations; verify every candidate against primary registries and papers (`check_note.py` pinned identifiers).
  - *Separate improvement value from new-codebase justification:* usability, accessibility, visualization, and interoperability are valid user needs, but evaluate whether contributing to an existing project solves them without ecosystem fragmentation.
  - *Document and repeat before release:* record intended users, unmet need, and limitations of existing alternatives, and **repeat the gap search before release** as the software landscape evolves.
- **Tip 2 — Contribute before you create:** Prioritize contributing to an established tool (new module, input/output format, documentation, usability, or interoperability) and **contacting maintainers of overlapping packages** for collaboration or consolidation. Make *"contribute upstream vs. create new package"* an explicit `user` row in `grill` before running `/lucid-lab:init` `repo` mode.
  - *Upstream AI-contribution rules:* review project AI policies, follow maintainer requirements, **transparently declare AI involvement** (`/lucid-lab:verify` `disclose`), never misrepresent AI-generated or AI-modified work as solely human-written, and verify scientific assumptions and technical choices before code review.
  - Create a separate codebase only when existing projects cannot accommodate the capability due to **substantially different scientific assumptions, architecture, or governance**.

## 2. Scope (architecture and maintenance capacity)

- **Tip 3 — Decide whether you are building a pipeline or a tool:** Clarify purpose, target users, inputs, outputs, and expected reuse. Distinguish a project-specific analysis pipeline (`new-analysis` + `Snakefile`) from a reusable package (`DESCRIPTION` / `pyproject.toml`) with public seams that accepts new data for users beyond the original developers.
  - *Strip buried cohort-specific hard-coding:* replacing hard-coded file paths with input arguments does not generalize cohort-specific normalizations, thresholds, or sample-group definitions (`<skill-dir>/../../hooks/ll verify knobs` + `grill` `inherited:` rows).
  - *Minimum testable scientific claim:* state the smallest refutable statement of what the tool does (e.g., improves metric X relative to a named comparator, reduces runtime/memory under defined conditions, or enables an analysis existing tools cannot perform). Avoid unmeasured adjectives (*"powerful"*, *"comprehensive"*, *"user-friendly"*) unless tied to a measurable criterion.
- **Tip 4 — Match the scope to what you can validate and maintain:** Bound exported functions, input formats, and analytical options to what the team can test, document, support, and keep compatible with dependencies. Park AI-generated extras under `## Parked` with a return condition (`grill`), and record high-lock-in API, container, or dependency choices in `.living/decisions.md` or `docs/adr/`.
  - *AI in maintenance and "no code change necessary":* when agents triage issues, reproduce bugs, propose fixes/regression tests (`/lucid-lab:harden`), or adapt dependency APIs, audit generated fixes and tests against regressions and **explicitly allow agents to conclude that no code change is necessary**.
  - *Named ownership and time reinvestment:* assign named leads for validation, documentation, user support, and dependency updates; maintain an explicit list of limitations and unsupported functionalities; reinvest time saved by AI in verification and maintenance rather than feature expansion.

## 3. Evidence (pre-registered criteria, 4 V&V levels, operating envelope)

- **Tip 5 — Define evaluation criteria before AI-assisted optimization:** Before `/lucid-lab:iterate` (`package`, `--mode method`, or `engine`) tunes algorithms, preprocessing, thresholds, defaults, or features, pre-specify **seven evaluation elements** in `grill` / the benchmark card: **(1) intended use, (2) test datasets or cases, (3) function-matched evaluation metrics** (correctness, predictive performance, runtime, resource consumption, or interoperability), **(4) comparator/baseline methods, (5) computational resources, (6) exclusion criteria, and (7) parameter-selection procedures**.
  - Freeze the evaluator (`<skill-dir>/../../hooks/llpy - ... freeze-evaluator < <skill-dir>/scripts/tree.py`), run `--kind baseline` and `--kind sanity` nodes, and keep **final evaluation data separate from development and agent-guided tuning**, partitioned by **donor, batch, site, or study** to prevent leakage (`"loops": "block"`).
  - Human-verify that AI-generated tests and evaluations assess intended use and claimed functionality rather than crash-free execution.
- **Tip 6 — Verify implementation and validate intended use (4 V&V levels, 5 software classes):** **Separately report Verification and Validation**, detailing tests, evidence, and limitations of each:
  - **Level 1 — Unit & seam verification:** Write a failing test first (`/lucid-lab:harden` seam-TDD, `package-plans.md`) against independent hand-worked literals, published worked examples, or version-pinned reference fixtures; expected values never come from the code under test.
  - **Level 2 — Integration, static analysis, regression & package checks:** Run full package checks (`R CMD check` including examples/vignettes, or `pytest && ruff`, parsed with `scripts/check_summary.py --exit <check exit>` so `no tests` never passes as green), `scilintr`, and code reviews. Neither successful execution nor high coverage proves correctness; inspect AI-generated tests and test data for failure-mode coverage.
  - **Level 3 — Reference-implementation, simulated-truth & functional validation:** Compare against version-pinned trusted implementations, verified input-output accuracy, interoperability, and simulated ground truth. **Simulated data test software functionality under simulator assumptions and cannot substitute for biological validation.**
  - **Level 4 — Intended-use biological & software-class validation:** Match validation to the **five software classes** (citing inspected diagnostic figures per `../../verify/references/plot-first.md`):
    1. *Biological-interpretation tools:* independent experimental annotations, benchmark datasets, orthogonal measurements, external cohorts, primary literature, and curated databases (LLM-proposed mechanisms or annotations remain **hypotheses** needing independent validation).
    2. *Predictive / ML models:* independent external cohorts or leave-one-study-out testing partitioned by donor, batch, site, or study.
    3. *Algorithmic implementations (e.g., sequence aligners, solvers):* trusted reference outputs on benchmark cases, I/O accuracy, and realistic workload reliability.
    4. *Computational pipelines:* end-to-end evaluation on representative inputs.
    5. *Database interfaces & infrastructure:* compatibility, failure modes, external-service disruptions, and workload performance.
- **Tip 7 — Test AI-assisted tools across intended use conditions:** Evaluate across **biological variation** (diverse cohorts, species/organisms, assays, sequencing depths, rare cell populations, independent cohorts / leave-one-study-out) and **technical variation** (file formats, **reference genome/annotation updates** such as GRCh38 vs. CHM13, dependency updates, OS/hardware setups, input sizes/edge cases, replication unit donor vs. cell, shuffled sample/feature order, missing levels yielding `NA` or error rather than silent zero/drop, sparse vs. dense parity, seed determinism, and external service conditions).
  - *Condition-specific reporting:* document evaluated datasets, organisms, platforms, and reference versions; report **condition-specific performance rather than averages alone**; explicitly state operational boundaries and declining or unsupported conditions.

## 4. Rigor (statistical soundness, dependencies, and human oversight)

- **Tip 8 — Verify statistical foundations and dependencies:** Treat every AI-suggested statistical test, model, default, threshold, normalization, filter, dependency, install script, license, and citation as an unverified claim:
  1. *Statistical model vs. data-generating process:* verify distributional match (e.g., negative-binomial models for discrete overdispersed counts vs. invalid t-tests on raw RNA-seq counts; donor-level replication).
  2. *Dependencies, install security & clean environment:* verify packages against official registries, pin versions, inspect AI-generated installation commands for transitive conflicts and security risks, audit licenses, and test execution in a **clean environment**.
  3. *Primary-source citation check:* verify every reference, DOI, author name, and technical detail against original sources (`<skill-dir>/../../hooks/ll verify report <hash> --resolve-citations`).
  4. *Parameter & default sensitivity analysis:* test sensitivity of results to AI-suggested thresholds, normalizations, filtering rules, and default parameters; record rationales and report when conclusions depend on them.
- **Tip 9 — Use AI to support collaboration, not replace expertise (3 oversight levels):** Treat AI review outputs (`/lucid-lab:review` 5 sub-agents, `/lucid-lab:plan-review`, `/lucid-lab:explore` `arena` multi-agent leads) strictly as **investigative leads, never conclusive proof**—consensus among multiple AI agents does not ensure accuracy. Match human oversight to consequences:
  - **Oversight Level A — Exploratory / internal prototype:** `mode explore` or `/lucid-lab:explore` synthetic prototype; non-reportable until promoted.
  - **Oversight Level B — Reusable research package / release:** approved `grill` plan, 4-level V&V, clean-environment CI, human code and assumption audit (`/lucid-lab:review`), and documented operational boundaries.
  - **Oversight Level C — Published scientific or clinical-grade claim:** full domain-expert comprehension and audit of version-controlled code and analytical assumptions, external/independent cohort validation, third-party clean-environment reproduction (`verify crate` / `verify reproduce`), and frozen provenance (`freeze <hash>` + `verify write`).

## 5. Delivery (reproducible evidence, limitations, and life-cycle plan)

- **Tip 10 — Release evidence, limitations, and a life-cycle plan (3 release maturity levels):** Promote any `iterate` winner (`exp/<winner>`) through an approved `grill` plan, `/lucid-lab:review`, clean re-run, `freeze`, and `/lucid-lab:verify` (tracking editable working copies in downstream analyses via `dev_packages` in `.lucid-lab/gate.json`).
  - *Clean-environment CI + examples:* support each key claim with benchmarks, exact commands, configurations, expected results, seeds, and software versions; automate installation, test execution, and **example/vignette execution** in clean CI environments alongside documented container/environment build specs (noting containers and CI alone do not guarantee cross-platform or hardware compatibility).
  - *Independent third-party reproduction:* have someone outside the authoring setup reproduce main results from **public documentation alone** in their active environment (`/lucid-lab:handoff`, `<skill-dir>/../../hooks/ll verify crate`, `<skill-dir>/../../hooks/ll verify reproduce`).
  - *Pre-release gap re-search & user-doc operational boundaries:* repeat the Tip 1 gap search before release; document tested configurations, organisms, platforms, reference versions, input ranges, known incompatibilities, failure modes (such as low sequencing depth or rare cell populations), uncertainty, and unsupported uses directly in **user documentation** (not only in publications).
  - *Explicit release maturity level and governance:* declare one of three project statuses on every release and README, and designate named leads for **bug reports, security, dependencies, and future ownership**:
    - **`experimental`** — delay release or mark `experimental` whenever clean-environment reproducibility, biological validation, or ongoing support capacity is not yet proven;
    - **`maintained`** — clean-environment CI and third-party reproduction passed, user-doc limitations published, and governance owners active;
    - **`deprecated`** — explicit deprecation triggers communicated upfront and set when maintenance ends or a better tool supersedes it.

## Skill routing across the 5 stages

| Stage | Primary Lucid Lab skills | Key artifact / command |
|---|---|---|
| 1. Foundation | `decision-status` (`research-note`), `grill`, `init` (`repo`) | Sourced gap note (`check_note.py`), upstream vs. new `user` row, `verify disclose` |
| 2. Scope | `grill`, `new-analysis`, `harden`, `init` | Minimum testable claim, `verify knobs`, `## Parked`, `.living/decisions.md` / `docs/adr/`, `"no code change necessary"` |
| 3. Evidence | `grill`, `harden` (seam-TDD), `explore`, `iterate` (`package`, `--mode method`, `engine`) | 7 pre-registered criteria, `freeze-evaluator`, 4 V&V levels, `check_summary.py`, donor/batch/study split |
| 4. Rigor | `review`, `plan-review`, `verify`, `explore` (`arena`) | 5-agent audit leads, `verify report --resolve-citations`, sensitivity checks, Oversight Levels A/B/C |
| 5. Delivery | `verify`, `handoff`, `grill` (promote) | Clean-env CI + examples, `verify crate` / `reproduce`, user-doc limitations, `experimental` / `maintained` / `deprecated` |
