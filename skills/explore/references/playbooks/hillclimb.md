# Playbook: Autonomous Hillclimb Optimization

Improve one measurable engineering or dev-split metric iteratively without slop or reward hacking. Restrict biological cohort optimization to explicitly designated dev/synthetic splits so sealed validation splits stay untouched.

## Steps

1. **Establish and prove the harness first.** Define one scalar metric, a stop target paired with a minimum attempt floor, and a regression check. Run a quick pilot confirming the harness separates a fast/good case from a broken/slow case and prints explicit error and work counts. For structured branch, evaluator, and stop-rule tracking, route into `/lucid-lab:iterate` (`<skill-dir>/../../hooks/ll iterate add ...` and `<skill-dir>/../../hooks/ll iterate freeze-evaluator` backed by `plans/tree.jsonl`). Done when baseline + sanity sensitivity are measured.
2. **Vet every number (7 checks).** Before accepting a gain, check: (a) actual limiter (profile once), (b) fair flags/tuning on both sides, (c) arithmetic/roofline sanity (impossible speedups indicate cache/no-op bugs), (d) zero silent errors or row/gene/NaN drops, (e) reproducibility across >=5 alternating A/B runs (median + range), (f) end-to-end share, and (g) real side effect (outputs written and non-empty).
3. **Iterate atomically on `exp/*`.** Test one mechanistic hypothesis per step (order compute ideas: skip work -> cache/dedupe -> shrink -> defer -> parallelize -> cheaper op). Keep ONLY changes that beat the noise floor with regression checks green; otherwise `git reset --hard` on the `exp/*` branch (keeping simplifications that hold the metric).
4. **Attack the premise on stalls.** After 2 consecutive failed attempts sharing one assumption, write that assumption down and run a targeted pilot test to verify or refute it before coding a third fix.
5. **Log every keep, pivot, and improvisation.** Record each accepted change, premise-test outcome, or recovery improvisation via `<skill-dir>/../../hooks/ll decide --mode explore --episode <ep> <log> <phase> <decision> <why> <evidence> <result>` (`--pilot` / `--improvised`), then summarize the full trail and remaining headroom for feedback.
