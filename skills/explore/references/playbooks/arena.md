# Playbook: Blinded Multi-Candidate Arena

Explore divergent solutions in parallel, judge them blind, and synthesize the strongest parts without statistical Frankencode.

## Steps

1. **Fix the rubric before spawning candidates.** Write 3–6 observable, gradeable criteria before fan-out and withhold the rubric from candidate workers so they optimize the problem, not the grader. For structured multi-branch arena logging and frozen evaluators, track arms through `/lucid-lab:iterate` (`<skill-dir>/../../hooks/ll iterate --mode method` and `<skill-dir>/../../hooks/ll iterate arena`). Done when criteria and candidate arm framing are written.
2. **Add an empirical control arm.** For statistical or modeling arenas, include a fast pilot **shuffled-label null** or known-answer synthetic arm to expose hallucinated signal immediately.
3. **Run isolated candidates under sanitized labels.** Spawn candidates in separate `exp/*` worktrees or `_explore/` dirs named `arm-a`, `arm-b`, `arm-c` (avoid model names or words like `eval`, `judge`, `candidate`).
4. **Judge blind across vendors.** Pass sanitized outputs and the fixed rubric to a read-only cross-vendor judge (swapping A/B order when two arms are close; order flips count as ties). Verify every winner claim by running the actual artifact.
5. **Synthesize cleanly and log.** Pick the cleanest extensible base. Graft diagnostics, QC checks, or code structure from losing arms by hand (keep statistical assumptions coherent—re-run end-to-end after any graft). Record the rubric, arm scores, pilot null check, and synthesis choices via `<skill-dir>/../../hooks/ll decide --mode explore --episode <ep> --pilot <log> <phase> <decision> <why> <evidence> <result>` and present the comparison for feedback.
