# Playbook: Empirical Pilot & Throwaway Prototype

Settle an open design, modeling, or visualization fork with empirical evidence instead of guessing. Adapted from Matt Pocock's prototype skill (MIT).

Use [../data-branch.md](../data-branch.md) when testing whether a method, threshold, or model behaves sensibly on a synthetic known-answer toy table (`examples/prototype_paired_toy.py` — run with `<skill-dir>/../../hooks/llpy <skill-dir>/examples/prototype_paired_toy.py`), or [../figure-branch.md](../figure-branch.md) when comparing three radically different plot geometries side by side. Print state after each action, flag impactful choices as `[human-stated]`/`user`, and remember synthetic prototypes establish V&V Levels 1–3 functional behavior, never Level 4 biological validity.

## Steps

1. **Name the decision first.** Write one sentence naming the exact question this pilot settles and the empirical signal that differentiates the options. Done when the fork and observable signal are stated.
2. **Run a small pilot in isolation.** Work inside `_explore/<slug>/`, an `exp/<slug>` worktree, or `.lucid-lab-artifacts/prototypes/`. Build 2–3 competing variants on a fast representative slice (or known-answer / shuffled-label control) and measure live output, runtime, or rendered figures.
3. **Compare side by side.** For plots or UI/report layouts, emit one labeled throwaway switcher HTML/figure stamped `EXPLORE / THROWAWAY — NOT REPORTABLE` so the user can inspect variants directly.
4. **Log every empirical finding and improvisation.** Append a row via `<skill-dir>/../../hooks/ll decide --mode explore --episode <ep> --pilot <log> <phase> <decision> <why> <evidence> <result>` (adding `--figure <path>` for plots, `--improvised` for fallbacks, or `--drift-from <ref>` for departures from prior agreements). Done when the winning direction and pilot evidence are recorded.
5. **Present the recommendation for feedback.** State what won, what lost, the raw pilot numbers/figures, and every decision or improvisation taken. Leave production scripts untouched until promoted in `mode mindful`.
