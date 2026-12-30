# explore

One front door for free optimization, creative prototyping, and empirical exploration while `mode explore` is active.

- **Invocation:** `/lucid-lab:explore <goal>` (Codex: `$lucid-lab:explore <goal>`), or loaded automatically in `mode explore`.
- **Operating contract:**
  1. Run small, fast **pilot experiments/tests** to gather empirical evidence whenever existing knowledge cannot definitively settle a choice.
  2. Record every impactful decision, pilot outcome, runtime improvisation, or departure from a prior agreement via `hooks/ll decide --mode explore --episode <ep>` (`--pilot`, `--improvised`, `--drift-from <ref>`, `--figure <path>`). Never decide or drift silently.
  3. Prioritize finishing the exploratory goal end-to-end, then raise a **Decisions, Pilots & Improvisations for Feedback** summary at the end.
- **Internal playbooks:** `prototype` (including synthetic known-answer toy prototypes in `data-branch.md`, `figure-branch.md`, and `examples/prototype_paired_toy.py`), `hillclimb`, `arena`, `figure-it-out` (under `skills/explore/references/playbooks/`).
- **Promotion boundary:** Never produces reportable results. Graduate winners with `hooks/ll verify promote <episode_id>`, `mode mindful`, and `/lucid-lab:grill`.
