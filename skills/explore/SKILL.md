---
name: explore
description: "Route ungated auto/explore goals to pilot experiments, throwaway prototypes, hillclimbing, or blinded arenas. Never produces reportable results or runs in mindful mode without mode explore."
---

# Lucid Lab: Auto/Explore Router

One front door for free optimization, creative prototyping, and empirical exploration in `mode explore`. Confirm `mode explore` is active first (`<skill-dir>/../../hooks/ll mode status`); if the repo is in `mindful` mode, ask the user to type `mode explore` (or switch to `/lucid-lab:grill` for reportable work).

## Operating Contract

Done when every uncertain fork is settled by pilot evidence, every impactful decision/improvisation is logged, and the closing feedback brief is delivered.

1. **Test empirically with pilot runs.** When existing files, docs, or domain knowledge leave a choice uncertain, run a fast pilot test (small data slice, synthetic known-answer case, or shuffled-label null) and decide from observed outputs rather than speculation.
2. **Record every impactful decision and improvisation.** Log each analytical fork, pilot outcome, fallback recovery, or departure from a prior agreement via `<skill-dir>/../../hooks/ll decide --mode explore --episode <ep> [--pilot] [--improvised] [--drift-from <ref>] [--figure <path>] <log> <phase> <decision> <why> <evidence> <result>` (optional `[plan_row] [source]`; see [decision-log.md](../grill/references/decision-log.md)). Keep the trail append-only so nothing changes silently.
3. **Improvise to finish, then ask for feedback.** Prioritize completing the exploratory goal end-to-end. When an unexpected snag occurs, improvise a clean recovery inside isolated scratch/worktree paths, log it immediately, and finish the deliverable before asking the user for feedback.
4. **Keep outputs non-reportable and isolated.** Write throwaway work under `_explore/`, `exp/*` branches/worktrees, or `.lucid-lab-artifacts/prototypes/` stamped `EXPLORE / THROWAWAY — NOT REPORTABLE`. Protect `data/raw/` and any frozen evaluator.

## Route the Goal to One Playbook

Match the user's goal to the single best playbook below and read only that file before starting. Done when the routed playbook's deliverable is complete.

| User goal | Playbook | Use for |
|---|---|---|
| Compare 2–3 designs, plots, or settle an empirical fork | [prototype](references/playbooks/prototype.md) | Decision-first pilot tests, throwaway code/plot variants, single HTML switcher. |
| Improve a metric or speed up a pipeline | [hillclimb](references/playbooks/hillclimb.md) | Sensitivity-proved frozen evaluator, 7-check benchmark vetting, single-hypothesis keep/revert on `exp/*`. |
| Race competing methods or architectures | [arena](references/playbooks/arena.md) | Pre-fixed rubric, sanitized labels, shuffled-label null arm, cross-vendor blind judge, code/viz graft. |
| Open-ended investigation or bespoke campaign | [figure-it-out](references/playbooks/figure-it-out.md) | Riskiest unknown first via pilot test, baseline before changes, `VERIFIED / NOT VERIFIED / INCONCLUSIVE`. |

For structured multi-branch optimization (`hillclimb`) or rubric-gated comparisons (`arena`) with frozen-evaluator tracking and `exp/*` branch isolation, route into `/lucid-lab:iterate` (`<skill-dir>/../../hooks/ll iterate ...`, backed by `tree.py`).

## Close Out & Hand Back

Done when every decision is logged and the closing feedback brief is printed:

1. **Deliver the result first** with exact paths, metrics, and inspected figures.
2. **Raise a `Decisions, Pilots & Improvisations for Feedback` block** summarizing every recorded choice, empirical pilot result, runtime improvisation, and departure from prior agreements so the user can steer afterwards.
3. **Give the promotion path** if the user wants reportable results: `<skill-dir>/../../hooks/ll verify promote <episode_id>`, then `mode mindful` and `/lucid-lab:grill`.

*Adapted from Matt Pocock's `prototype` skill (MIT); see `THIRD_PARTY_NOTICES.md`.*
