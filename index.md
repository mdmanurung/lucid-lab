# Lucid Lab

`Lucid Lab` is a standalone plugin for Claude Code, Codex, OpenCode, and Antigravity that keeps
computational analysis decisions with the researcher. It provides two operating modes across any
git repository:

- **Mindful harness (`mode mindful`)** — turns a research question into a sourced, numbered plan
  (`grill`), pauses covered execution behind a one-screen approval card (`approve`), records
  deterministic receipts, and compares what ran against what you approved (`verify`) across
  [4-layer validation](docs/validation-recipes.md), with configurable autonomy
  (`mode harness default|supervised|airlock`).
- **Explore mode (`mode explore`)** — runs ungated empirical pilot tests, throwaway prototypes,
  hillclimbing, and blinded arenas (`/lucid-lab:explore`) protected by a 2-rule catastrophic safety
  fuse, keeping exploratory outputs apart from reportable work until explicitly promoted
  (`verify promote`).

Lucid Lab also ships an optional `.living/` project-memory and scientific review layer absorbed and
adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT). Every
unchecked item is reported as a gap, never as a pass. Whether researchers decide better or faster
with it was not tested.

:::{figure} docs/figures/overview.svg
:align: center
:alt: A researcher states a question, an agent proposes a sourced plan, the researcher approves, covered work leaves records, and verification compares the records with the plan.
:class: ll-hero-figure
:::

::::{grid} 1 2 3 3
:gutter: 2

:::{grid-item-card} Installation {octicon}`plug;1em;`
:link: docs/installation
:link-type: doc

New to *Lucid Lab*? Install on Claude Code, Codex, OpenCode, or Antigravity and check Python 3.12+ requirements.
:::

:::{grid-item-card} Tutorials {octicon}`play;1em;`
:link: docs/tutorials/index
:link-type: doc

Follow the 10-minute quickstart, the simulated vaccine-cohort walkthrough, and 11 real-project episodes.
:::

:::{grid-item-card} User guide {octicon}`info;1em;`
:link: docs/user_guide/index
:link-type: doc

Learn the four-step loop, dual mode (`explore` vs `mindful`), 4-layer validation, and task guides.
:::

:::{grid-item-card} Reference {octicon}`book;1em;`
:link: docs/commands
:link-type: doc

Look up every typed command, all 20 skills, `gate.json` settings, schemas, and host compatibility.
:::

:::{grid-item-card} Developer {octicon}`code;1em;`
:link: docs/developer/index
:link-type: doc

Run the test suite, gate-diff oracle, cross-host checks, and inspect architectural decisions.
:::

:::{grid-item-card} GitHub {octicon}`mark-github;1em;`
:link: https://github.com/mdmanurung/lucid-lab

Found a bug or want to contribute? Browse the source code, issues, and release notes on GitHub.
:::
::::

```{toctree}
:hidden: true
:maxdepth: 2
:titlesonly: true

docs/installation
docs/tutorials/index
docs/user_guide/index
docs/commands
Developer <docs/developer/index>
FAQ <docs/faq>
Changelog <https://github.com/mdmanurung/lucid-lab/blob/main/CHANGELOG.md>
GitHub <https://github.com/mdmanurung/lucid-lab>
```
