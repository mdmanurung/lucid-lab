# Playbook: Open-Ended Empirical Campaign (Figure It Out)

Drive an unfamiliar or multi-part exploratory question to a clear, evidence-backed conclusion without blocking on routine steps.

## Steps

1. **Identify the riskiest unknown and pilot it first.** List the top 1–3 empirical uncertainties that could invalidate the whole direction. Run cheap pilot tests on the riskiest one immediately before building scaffolding. Done when each critical unknown has an observed signal.
2. **Pin a baseline before iterating.** Capture the starting metrics, data shapes, or diagnostic plots so later changes compare against a real reference.
3. **Build small rerunnable levers.** After doing a manual check once, turn it into a short rerunnable script inside `_explore/` so the result is reproducible and easy to promote to `mindful` mode later.
4. **Improvise cleanly and log every fork.** When an unexpected data quirk, missing package, or failed assumption appears, improvise a workaround to finish the campaign, logging each fork, pilot outcome, improvisation, or departure from prior agreements via `<skill-dir>/../../hooks/ll decide --mode explore --episode <ep> <log> <phase> <decision> <why> <evidence> <result>` (`--pilot`, `--improvised`, `--drift-from <ref>`).
5. **Classify every claim honestly and ask for feedback.** Label each conclusion `VERIFIED` (proven on real artifact), `INCONCLUSIVE` (mixed or noisy signal), or `NOT VERIFIED` (unchecked), then close with the `Decisions, Pilots & Improvisations for Feedback` ledger.
