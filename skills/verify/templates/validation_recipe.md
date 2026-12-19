---
recipe_id: VR-<YYYYMMDD>-<short-slug>
card_hash: <8-char-approved-card-hash>
artifact_class: analysis-pipeline # analysis-pipeline | reusable-package
status: draft # draft | active | verified | verified-with-gaps
owner: <researcher-name>
---

# Validation Recipe: <Analysis or Package Name>

> **Lucid Lab Rule:** A check only moves from `gap` to `pass` when backed by a `gate` `receipt` (or explicit `user` hand-check record). Passing Layer 1 never implies passing Layers 2–4.

## Pre-Specified Claims & Acceptance Criteria

| Claim ID | Scientific / Functional Claim | Provenance (`user` / `repo:` / `default:`) | Required Layers |
|---|---|---|---|
| `C1` | `<Primary quantitative or functional claim and pre-specified acceptance threshold>` | `user` | `L1, L2, L3, L4` |
| `C2` | `<Secondary claim, boundary condition, or package contract>` | `repo:SPEC.md` | `L1, L4` |

## Layer 1: Implementation Verification (Did it run right?)

| Check ID | Check Description | Command / Test | Pass Criterion | Receipt ID | Status (`pass` / `fail` / `gap`) |
|---|---|---|---|---|---|
| `L1.1` | **Receipt & provenance match** | `<skill-dir>/../../hooks/ll verify report <hash>` | Exit 0; no unattributed outputs | `<receipt-id>` | `gap` |
| `L1.2` | **Data contract & schema** | `data-contract-check` | All contract assertions pass; 0 blocking alerts | `<receipt-id>` | `gap` |
| `L1.3` | **Unit & regression tests** | `pytest` / `testthat::test_local()` | All tests pass; no skipped assertions | `<receipt-id>` | `gap` |
| `L1.4` | **Deterministic figures & numbers** | `Scripted build check` | All figures/tables regenerate deterministically | `<receipt-id>` | `gap` |

## Layer 2: Biological / Scientific Validation (Is it scientifically right?)

| Check ID | Validation Type | Concrete Test & Expected Biological Behavior | Provenance | Receipt ID / Hand-Check | Status (`pass` / `fail` / `gap`) |
|---|---|---|---|---|---|
| `L2.1` | **Positive control** | *Expected effect direction in known canonical markers* | `<user / repo:>` | `<receipt-id / hand-check>` | `gap` |
| `L2.2` | **Negative / null control** | *Permuted labels or isotype control yields null effect* | `<user / repo:>` | `<receipt-id / hand-check>` | `gap` |
| `L2.3` | **Statistical assumption audit** | *Residual diagnostics, dispersion/collinearity, and multiple-testing correction verified in code* | `<user / repo:>` | `<receipt-id / hand-check>` | `gap` |
| `L2.4` | **Data leakage check** | *Group/donor-level split strictly enforced; preprocessing fit on training fold* | `<user / repo:>` | `<receipt-id / hand-check>` | `gap` |
| `L2.5` | **External / literature sanity check** | *Effect sizes and directions align with known biology or reference cohort; discrepancies investigated via `diagnose-result`* | `<user / repo:>` | `<receipt-id / hand-check>` | `gap` |

## Layer 3: Parameter Robustness & Sensitivity (Does it hold under perturbation?)

| Check ID | Perturbation Axis | Sweep / Stress-Test Design | Stability Criterion | Receipt ID | Status (`pass` / `fail` / `gap`) |
|---|---|---|---|---|---|
| `L3.1` | **Hyperparameter / threshold sweep** | *Vary key thresholds/priors ±20% or across 3 sensible settings* | `<Stability threshold, e.g., rank/effect direction preserved>` | `<receipt-id>` | `gap` |
| `L3.2` | **Seed & resampling stability** | *Run across ≥3 random seeds or 80% subsamples* | `<Stability threshold across seeds/subsamples>` | `<receipt-id>` | `gap` |
| `L3.3` | **Edge-case & noisy inputs** | *Low-count inputs, missing covariates, unbalanced batches, singleton groups* | `<Graceful handling; no silent NaNs or crashes>` | `<receipt-id>` | `gap` |
| `L3.4` | **Fair baseline comparison** *(if benchmarking)* | *Competing methods tuned with equal effort on ≥2 diverse datasets* | `<Pre-specified comparison metric reported>` | `<receipt-id>` | `gap` |

## Layer 4: Clean-Environment Reproducibility (Can someone else run it?)

| Check ID | Check Description | Clean-Env Procedure | Pass Criterion | Receipt ID | Status (`pass` / `fail` / `gap`) |
|---|---|---|---|---|---|
| `L4.1` | **Dependency lockfile** | Inspect `renv.lock`, `conda`/`pixi.lock`, `uv.lock`, or container digest | Lockfile present and pins all runtime dependencies | `<receipt-id>` | `gap` |
| `L4.2` | **Fresh-environment execution** | Build clean env and run top-to-bottom | Completes end-to-end without manual intervention | `<receipt-id>` | `gap` |
| `L4.3` | **Output equivalence** | Compare fresh-env outputs against approved `receipt` outputs | Checksums / numerical values match within tolerance | `<receipt-id>` | `gap` |
| `L4.4` | **Minimal runnable example** *(required for `reusable-package`)* | Run quickstart example from README/docs on bundled sample data in `<2 min` | Completes in `<2 min` with expected output | `<receipt-id>` | `gap` |

## Summary & Gap Rollup (Consumed by verify and report)

- **Layer 1 (Implementation):** `<passed>/<total>` (`<n>` gaps)
- **Layer 2 (Biological):** `<passed>/<total>` (`<n>` gaps)
- **Layer 3 (Robustness):** `<passed>/<total>` (`<n>` gaps)
- **Layer 4 (Clean-Env):** `<passed>/<total>` (`<n>` gaps)

### Accepted Gaps & Known Limitations

- `<List each remaining gap, why it is accepted for the current artifact class, and the condition under which it must be closed before release or publication.>`
