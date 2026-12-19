# Package development lifecycle (Avila et al. 2026)

Apply this lifecycle whenever iterating on R or Python bioinformatics packages or reusable scientific tools with Lucid Lab skills. Adapted from Avila JP et al. (2026) *"Ten quick tips for releasing trustworthy bioinformatics tools built with artificial intelligence"*, *PLOS Computational Biology* 22(12): e1015015 (`https://doi.org/10.1371/journal.pcbi.1015015`).

## 1. Foundation (before writing code)

- **Tip 1 — Prove the gap before building:** Search literature, CRAN, Bioconductor, PyPI, Bioconda, nf-core, and benchmarks before scaffolding (`/lucid-lab:decision-status` `research-note` or `/lucid-lab:grill` retrieval). Document intended users, unmet needs, and gaps in existing alternatives.
- **Tip 2 — Contribute before you create:** Make *"contribute/extend an existing tool vs. create a new package or module"* an explicit `user` decision in `grill` before running `/lucid-lab:init` `repo` mode.

## 2. Scope (architecture and maintenance capacity)

- **Tip 3 — Decide whether you are building a pipeline or a tool:** Classify the deliverable in `grill`: a project-specific analysis (`new-analysis` + `Snakefile`), a workflow pipeline, or a reusable package (`DESCRIPTION` / `pyproject.toml`) with public seams. Do not package a single-study script as a general tool without generalization seams.
- **Tip 4 — Match the scope to what you can validate and maintain:** Restrict exported functions, input formats, and parameter options to what you can test, document, and maintain. Park AI-suggested extras under `## Parked` with a return condition (`grill`), and record high-lock-in API, container, or dependency choices in `.living/decisions.md` or `docs/adr/`.

## 3. Evidence (pre-registered criteria, 4 V&V levels, operating envelope)

- **Tip 5 — Define evaluation criteria before AI-assisted optimization:** Before `/lucid-lab:iterate` (`package`, `--mode method`, or `engine`) tunes algorithms, thresholds, or runtime, approve the `user` plan rows in `grill` (`run command`, `readout`, `noise floor`, `repair cap`, `stop rule` / `iteration floor`), freeze the benchmark card and evaluator (`<skill-dir>/../../hooks/llpy - ... freeze-evaluator < <skill-dir>/scripts/tree.py`), set `--replicates`, `--margin`, seeds, `--kind baseline` and `--kind sanity` nodes, and partition a **sealed held-out split** by donor, batch, or study to prevent data leakage and overfitting (`"loops": "block"`).
- **Tip 6 — Verify implementation and validate intended use (4 levels):** Verification checks code correctness; validation checks scientific claims across four complementary levels:
  - **Level 1 — Unit & seam verification:** Write a failing test first (`/lucid-lab:check-first`, `package-plans.md`) against hand-worked literals; expected values never come from the code under test.
  - **Level 2 — Integration, static analysis & package checks:** Run full package checks (`R CMD check` / `pytest && ruff`, parsed with `scripts/check_summary.py --exit <check exit>` to distinguish `no tests` from `fail` and `pass`) and `scilintr`. Manually review AI-generated tests so they test claimed behavior and failure modes, not just crash-free execution.
  - **Level 3 — Reference-tool & known-truth validation:** Compare outputs against trusted implementations (pinning tool name and version in fixture headers) and simulated ground truth.
  - **Level 4 — Intended-use biological validation:** Evaluate on realistic biological datasets and operating conditions—not toy or simulated examples alone—citing inspected diagnostic figures (`/lucid-lab:check-first` plot-first rule).
- **Tip 7 — Test AI-assisted tools across intended use conditions:** Define supported input bounds and test biological/technical variation (`package-plans.md` + `/lucid-lab:review` tripwires): replication unit (donor vs cell), shuffled sample/feature order, missing levels (`NA` or error, never silent drop or zero), edge sizes (single donor, all-zero feature, empty input), sparse vs dense parity, seed determinism, and clean-environment runs.

## 4. Rigor (statistical soundness, dependencies, and human oversight)

- **Tip 8 — Verify statistical foundations and dependencies:** Treat every AI-suggested model, distributional assumption, default, dependency, install script, license, and citation as an unverified claim. Run `/lucid-lab:review` (statistical and code checklists), audit dependency/license compatibility, and resolve citations (`<skill-dir>/../../hooks/ll verify report <hash> --resolve-citations`).
- **Tip 9 — Use AI to support collaboration, not replace expertise:** Keep consequential choices with human experts (`grill` never defaults impactful choices; only the researcher types `approve` or `freeze <hash>`). Use `/lucid-lab:plan-review` or `iterate` `--ultracode` 4-lens refutation (`leakage`, `statistics`, `code`, `blast_radius`) as investigative leads, and use `handoff` or `grill questionnaire` to align collaborators.

## 5. Delivery (reproducible evidence, limitations, and life-cycle plan)

- **Tip 10 — Release evidence, limitations, and a life-cycle plan:** Promote any `iterate` winner (`exp/<winner>`) through an approved `grill` plan, `/lucid-lab:review`, `freeze`, clean re-run, and `/lucid-lab:verify` (`PROVENANCE.md`, `disclose`, `crate`; track working copies in downstream analyses via `dev_packages` in `gate.json`). Before release, require: pinned environments/CI checks, transparent benchmarks, an explicit **Known limitations & unsupported inputs** section, a **maintenance & governance** plan, and **explicit deprecation or experimental-status criteria** (delaying release or marking experimental when reproducibility or maintenance capacity is unestablished).
