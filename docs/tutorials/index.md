# Tutorials

The quickest way to learn Lucid Lab is to follow the 10-minute quickstart and the end-to-end
vaccine-cohort walkthrough. Commands below use `/lucid-lab:` on Claude Code, OpenCode, and
Antigravity; on Codex, use `$lucid-lab:`.

:::{note}
Need host setup first? See [Installation](../installation.md). Every figure in the walkthrough is
regenerable locally from the simulated known-truth fixture in `tests/fixtures/mycelium-project/`.
For quick answers to common workflow questions, see the [FAQ](../faq.md).
:::

## Quick start

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} Quickstart (10 minutes)
:link: /docs/start/first-plan
:link-type: doc

Install, enable the gate, plan one task with `grill`, type `approve`, run covered steps, and check
the record with `verify`.
:::

:::{grid-item-card} Walkthrough: one analysis, start to finish
:link: /docs/walkthrough
:link-type: doc

Follow a 12-donor vaccine-cohort analysis with known truth from sourced plan to approval card,
receipts, figures, and verification gaps.
:::
::::

## Worked sessions and practice

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} A worked example
:link: /docs/example
:link-type: doc

Read the full real-session transcript captured from replaying the vaccine-cohort fixture through
the gate and `verify`.
:::

:::{grid-item-card} Verification exercise
:link: /docs/exercise
:link-type: doc

Practice reading synthetic verification reports (`verify exercise`) and spotting gaps versus
blocking discrepancies.
:::
::::

## Real-project episodes

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} Real-project examples (E01–E11)
:link: /docs/examples/index
:link-type: doc

Eleven short episodes from real analyses showing when a check fired, when one missed, and how
exploration stayed separate from reportable work.
:::

:::{grid-item-card} Track changes: interactive report demo
:link: /docs/examples/track-changes
:link-type: doc

Inspect a real offline `track-changes` HTML report and historical journal showing plan drift,
re-pins, and evidence links.
:::
::::

```{toctree}
:maxdepth: 2
:hidden:

../start/first-plan
../walkthrough
../examples/index
```
