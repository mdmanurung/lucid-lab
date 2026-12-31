# Real-project examples

Short episodes from real analyses, with names and data changed. Every example shows what happened
when a check fired, when one missed, or when exploration stayed separate from reportable work.

Two projects supplied the episodes: a single-cell study and an antibody cohort. Each page names the
file or output it shows.

## Consent and visibility

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} E01. A chat "yes" is not an approval
:link: /docs/examples/E01-chat-yes-is-not-consent
:link-type: doc

Control point: **consent** — conversational agreement did not authorize execution until typed explicitly.
:::

:::{grid-item-card} E02. The plan named scripts, not the workflow tool
:link: /docs/examples/E02-command-the-plan-did-not-name
:link-type: doc

Control point: **consent** — an unlisted gated launcher command was blocked even when scripts were named.
:::

:::{grid-item-card} E04. A plan question exposed wrong project docs
:link: /docs/examples/E04-duplicate-aliquots
:link-type: doc

Control point: **visibility** — sourcing plan choices surfaced duplicate aliquots before code ran.
:::

:::{grid-item-card} E05. The documented folder did not exist
:link: /docs/examples/E05-documented-folder-does-not-exist
:link-type: doc

Control point: **visibility** — turning a hoped-for claim into a check caught a missing input path early.
:::

:::{grid-item-card} E09. Hook ran under Python 3.6 and failed open
:link: /docs/examples/E09-python36-fail-open
:link-type: doc

Control point: **visibility** — an old interpreter failed open visibly, left a log record, and was later fixed.
:::
::::

## Verification and honesty

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} E03. A sign error fixed via a one-step plan
:link: /docs/examples/E03-sign-flipped-comparison
:link-type: doc

Control point: **honesty** — a flipped contrast made a report sentence false; the fix went through a new approval.
:::

:::{grid-item-card} E07. Unplanned script ran, planned step unrecorded
:link: /docs/examples/E07-verify-unplanned-and-unrecorded
:link-type: doc

Control point: **honesty** — `verify` separated what actually executed from what the plan expected.
:::

:::{grid-item-card} E08. Researcher hand check caught a failed job
:link: /docs/examples/E08-verify-blind-spot-failed-job
:link-type: doc

Control point: **honesty** — a real blind spot showing why `verify` records never replace scientific inspection.
:::
::::

## Override, exploration, and continuity

::::{grid} 1 2 2 2
:gutter: 2

:::{grid-item-card} E06. One-line fix after failure: re-pinned and re-approved
:link: /docs/examples/E06-edited-script-repinned
:link-type: doc

Control point: **override** — editing an approved script triggered a re-pin notice and clean freeze review.
:::

:::{grid-item-card} E10. Exploring without a plan: session-scoped and separate
:link: /docs/examples/E10-explore-is-session-scoped
:link-type: doc

Control point: **override** — opt-in exploration stayed logged and never leaked into reportable results.
:::

:::{grid-item-card} E11. A handoff that saved the next session
:link: /docs/examples/E11-handoff-carries-the-lessons
:link-type: doc

Control point: **reversibility** — carrying locked decisions and dead ends prevented repeating a failed path.
:::

:::{grid-item-card} Track changes: interactive report demo
:link: /docs/examples/track-changes
:link-type: doc

Explore a full synthetic `track-changes` brief, offline HTML report, and durable historical journal.
:::
::::

```{toctree}
:hidden:
:maxdepth: 1

E01-chat-yes-is-not-consent
E02-command-the-plan-did-not-name
E03-sign-flipped-comparison
E04-duplicate-aliquots
E05-documented-folder-does-not-exist
E06-edited-script-repinned
E07-verify-unplanned-and-unrecorded
E08-verify-blind-spot-failed-job
E09-python36-fail-open
E10-explore-is-session-scoped
E11-handoff-carries-the-lessons
track-changes
```
