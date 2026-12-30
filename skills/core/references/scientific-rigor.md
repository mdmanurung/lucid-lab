# Scientific Rigor & Anti-Slop Operating Standard

This standard operationalizes the *PLOS Computational Biology* Ten Simple Rules synthesis (2013–2026: `2013`, `2014`, `2015`, `2017`, `2018`, `10.1371/journal.pcbi.1011319`, `10.1371/journal.pcbi.1011767`, `10.1371/journal.pcbi.1013588`, `10.1371/journal.pcbi.1014627`, `10.1371/journal.pcbi.1014882`, `10.1371/journal.pcbi.1015015`) inside Lucid Lab workflows.

## Core Mandate

Every computational artifact—whether an exploratory notebook, a study-specific analysis pipeline, or a reusable package—must be justified by a real capability or scientific gap, bounded to what can be validated, backed by deterministic provenance (`card`, `gate`, `receipt`), and honest about unverified assumptions (`gap`). Implementation execution never substitutes for scientific validation.

---

## The 17 Enforceable Rules

1. **Prove the gap before building (Anti-Slop).**
   Before creating a new package, pipeline, or helper, document what existing tools (`CRAN`, `Bioconductor`, `PyPI`, `Bioconda`, `nf-core`, or repository utilities) cannot do and why creating is justified over contributing upstream.

2. **Declare artifact class explicitly.**
   Every `plan` and `card` must declare one artifact class: `exploratory`, `analysis-pipeline`, or `reusable-package`. Validation and governance depth follow the declared class.

3. **Bound scope to what can be validated.**
   Reject unbounded feature creep. State a minimum testable scientific or functional claim and park out-of-scope ideas rather than shipping unvalidated code.

4. **Separate EDA from confirmatory results (EDA Firewall).**
   Exploratory data analysis (`exploratory`) may generate hypotheses, never confirmatory claims. Confirmatory analyses must run under an approved `plan` and `card` with frozen inputs and hypotheses.

5. **Pre-specify evaluation criteria before optimization.**
   Define metrics, thresholds, contrasts, and stopping rules on the `plan` before tuning parameters or comparing methods. Any post-hoc edit requires `track-changes` and re-approval.

6. **Never delegate statistics to LLM intuition.**
   Do not accept unconfirmed `default:` statistical tests, multiplicity corrections, or priors. Never compute or report p-values, confidence intervals, effect sizes, or sample counts in prose—derive them from executed scripts. Flag AI-assisted p-hacking, circularity, and data leakage.

7. **Audit methods, APIs, formulas, versions & licenses first.**
   Verify external packages, function signatures, statistical formulas, pinned versions, and licenses via check-first seam-TDD (`/lucid-lab:harden`) against primary sources before relying on them. Flag any unverified item as `gap` on the `card`.

8. **Respect Five Safes & least privilege.**
   Enforce the Five Safes (safe projects, people, settings, data, outputs) and least-privilege access. Never expose restricted data, credentials, or unapproved identifiers in logs, prompts, or outputs.

9. **Enforce deterministic provenance for all data & figures.**
   Keep raw data immutable. Zero generative-AI fabrication, interpolation, or retouching of data or figures is permitted. Every reported figure, table, and numerical claim must trace to a versioned script and its `gate` `receipt`.

10. **Separate Implementation Verification from Scientific Validation.**
    A script running without error or passing unit tests (Implementation Verification) never implies biological or statistical correctness (Scientific Validation). Any unrun validation layer is a `gap`, never a pass.

11. **Fair & anti-overoptimistic benchmarks.**
    Compare against strong, properly tuned baselines on held-out or independent splits (blocking by donor, batch, or study). Report negative results, runtime/memory costs, and failure modes alongside wins.

12. **Prevent silent context drift and silent decision changes (all modes).**
    Re-anchor long or multi-step sessions to the approved `card` hash and primary source files. Never make impactful decisions silently or drift silently from previous agreements. In `mode explore`, run fast pilot experiments/tests for empirical evidence whenever existing knowledge cannot definitively settle a choice. In all modes, when unexpected issues require improvising to finish, log the decision or improvisation immediately (`<plugin>/hooks/ll decide --improvised` / `--drift-from <ref>`), prioritize completing the task, and surface every recorded decision and improvisation at the end for researcher feedback. When context grows stale or boundaries shift, trigger a structured `handoff` rather than continuing on memory.

13. **Require clean-environment reproducibility.**
    Record explicit environment locks (`renv`, `conda`, `uv`, `pixi`, or container image) and random seeds so a clean environment reproduces results. Missing environment locks or unseeded stochasticity must be recorded as a `gap`.

14. **Ship Limitations, Assumptions & Known Failure Modes with every result.**
    Every report, package release, and validation summary must explicitly document model assumptions, data boundaries, accepted `gap`s, and known failure modes.

15. **Maintain traceable AI disclosure.**
    Record AI assistance transparently using `verify disclose` linked to approved `card` hashes and human-verified `user` / `repo:` attributions.

16. **Enforce package lifecycle governance.**
    Every reusable package must declare an explicit lifecycle status (`experimental`, `maintained`, or `deprecated`), a named maintainer, a minimal runnable example on bundled sample data, and explicit deprecation criteria.

17. **Turn every caught failure into a guardrail.**
    Capture caught defects, silent assumptions, and review findings in `.living/` and convert recurring or high-impact failure modes into automated structural checks via `/lucid-lab:harden`.
