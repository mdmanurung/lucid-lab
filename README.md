# Lucid Lab

**Use an LLM for analysis without handing it your judgement.**

Lucid Lab is a standalone plugin for Claude Code, Codex, OpenCode, and Antigravity that keeps computational analysis decisions with the researcher. Before anything runs, `grill` surfaces each consequential choice with its source; during execution, an optional gate blocks covered runs that no approved plan names and writes receipts; afterwards, `verify` checks the record against the plan and marks anything unchecked as a gap. Whether researchers decide better or faster with it was not tested.

It works in any git repository out of the box and includes an optional living project-memory and scientific review layer (`.living/` decisions, learnings, findings, claim ledger (`.living/claims.json`, strongly recommended for multi-conclusion analyses; see [claim-ledger.md](skills/core/references/claim-ledger.md)), convention packs, and multi-specialist review) absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT). No separate Mycelium plugin is needed.

## Install

Requires Python 3.12 or later.

```bash
# Claude Code
claude plugin marketplace add mdmanurung/lucid-lab
claude plugin install lucid-lab@lucid-lab

# Codex (CLI 0.160.0+; then trust hooks in the desktop app)
codex plugin marketplace add mdmanurung/lucid-lab
codex plugin add lucid-lab@lucid-lab

# Antigravity (CLI 1.6.0+)
agy plugin install /path/to/lucid-lab
```

See the [Quickstart](docs/start/first-plan.md) for your first 10 minutes, and [Installation](docs/installation.md) for OpenCode setup, Codex desktop hook approval, the task tracker (`tracker off`), and upgrading legacy `mycelium` or `mycelium-extra` repositories (`./hooks/ll migrate --repo .`).

<details>
<summary>Codex CLI hook approval, upgrades, and legacy migration</summary>

- **Upgrades & marketplace sync:** Run `codex plugin marketplace upgrade lucid-lab` (check `codex plugin list --json`) or `codex update` to pull new releases from the marketplace source.
- **Hook trust in Codex 0.169.0+:** Codex binds each hook approval to the installed plugin's contents, so after every Lucid Lab upgrade or reinstall, fully quit and reopen the Codex desktop app, trust the fourteen Lucid Lab command hooks there, and restart Codex. You can open `/hooks` in the CLI to inspect them (or check `hooks/list` / `trustStatus`), but on Codex 0.169.0 approving in the CLI may show the hooks as trusted while saving an incomplete approval that still skipped them.
- **Handoffs & legacy migration:** Hook-driven handoffs write to `SESSION HANDOFF PATH`. Use `$lucid-lab:core` to migrate older `.living/` or `mycelium-extra` repositories (`./hooks/ll migrate --repo .`). Migration is idempotent.

</details>

## The four primary verbs

<!-- BEGIN:gen:readme_verb_summary -->
Start with four entry verbs; the remaining 20 skills stay available as specialist commands and aliases (`where --skills` lists all 24).
<!-- END:gen:readme_verb_summary -->

| Verb | You type | What happens |
|---|---|---|
| [Plan](docs/plan.md) | `/lucid-lab:grill <question>` | Proposes a numbered plan where each choice names its source. Nothing runs (when the gate is on, type [`approve`](docs/approve.md) to allow covered scripts). |
| Run | `/lucid-lab:analyze` | Executes approved steps using registered datasets, convention packs, and `scilintr`, and records run receipts. |
| [Verify](docs/verify.md) | `/lucid-lab:verify <hash>` | Compares receipts and outputs with the plan; unchecked items show as gaps. |
| [Orient](docs/guides/stay-oriented.md) | `where` or `/lucid-lab:where` | Shows the analysis orientation card, switches focus (`focus`), and routes to specialist skills such as [`handoff`](docs/handoff.md) (`where --skills`). |

### Two modes: Mindful and Explore

- **Mindful** (default): gated plan approval, run receipts, and zero-JSON autonomy control via typed `mode harness <default|supervised|airlock|enforce|shadow>` (`mode preview` to inspect).
- **Explore** (`mode explore` + `/lucid-lab:explore`): ungated scratch pilots, throwaway prototypes, hillclimbing, and arenas under a 2-rule safety fuse (protecting `data/raw/` and git history), auto-returning to `mindful` on new sessions. Promote findings to reportable work with `hooks/ll verify promote <episode_id>`, `mode mindful`, and `/lucid-lab:grill`.

## Limits

The approval gate denies a covered run that no approval names, of the command forms it reads ([Limits](docs/approval-gate.md#limits) lists untraced forms such as `make` and commands you run yourself). It is not a security boundary, and `verify` checks what ran rather than whether the science is right.

## Go deeper

- **[Quickstart](docs/start/first-plan.md)** & **[Documentation site](https://mdmanurung.github.io/lucid-lab/)** — start with one planned run, then add depth only as needed.
- **[Scientific Rigor & Anti-Slop Operating Standard](skills/core/references/scientific-rigor.md)** & **[4-Layer Validation Recipe](docs/validation-recipes.md#the-4-layer-validation-recipe)** — `L1` Implementation, `L2` Biological/Scientific, `L3` Parameter Robustness, `L4` Clean-Environment Reproducibility (passing Layer 1 never implies passing Layers 2–4).
- **[Visualization style](skills/core/references/visualization-style.md)** & **[Declared workflows](skills/core/references/workflow-guide.md)** — plot-category rules (`PaCMAP`, `PCA`, `boxplots`, `violins`, `scatter`, `heatmaps`) and Snakemake / DVC / R `{targets}` (`_targets.R`) pipelines.
- **[Walkthrough](docs/walkthrough.md)** & **[Worked example](docs/example.md)** — one simulated study from question to verified provenance.
<!-- BEGIN:gen:readme_all_skills_bullet -->
- **[All 24 skills](docs/concepts/jobs.md)**, **[Commands](docs/commands.md)** & **[Package development](docs/guides/develop-a-package.md)** — full skill map, typed commands, and iterative tool development.
<!-- END:gen:readme_all_skills_bullet -->
- **[Development](docs/development.md)** & **[Decisions](docs/decisions.md)** — test suite, release steps, and design choices.

## Citation and license

Citation metadata is in [CITATION.cff](CITATION.cff) (DOI: `TODO-DOI`). Contributing guidelines: [CONTRIBUTING.md](CONTRIBUTING.md). MIT License: [LICENSE](LICENSE).

Lucid Lab absorbed and adapted `.living/` project memory, convention packs, and living-repository skills from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, Mycelium Contributors, Arjun Raj Laboratory, MIT), alongside skills adapted from Matt Pocock (MIT). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [MYCELIUM_LICENSE](skills/new-analysis/templates/MYCELIUM_LICENSE).
