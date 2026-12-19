# Lucid Lab

**Use an LLM for analysis without handing it your judgement.**

Lucid Lab is a standalone plugin for Claude Code, Codex, OpenCode, and Antigravity that keeps computational analysis decisions with the researcher. Before a run it shows each consequential choice with its source. After a run it compares what ran against the approved plan and shows any unchecked item as a gap. Whether researchers decide better or faster with it was not tested.

It works in any git repository out of the box and includes an optional `.living/` project-memory and scientific review layer absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT).

![A researcher states a question, an agent proposes a sourced plan, the researcher approves, covered work leaves records, and verification compares the records with the plan.](docs/figures/overview.svg)

## Five core terms

| Word | Means |
|---|---|
| gate | A hook that checks each command the agent tries and denies a covered run that no approved plan names. |
| plan | A numbered table of steps, each choice marked with who made it (`user`, `repo:`, or `default:`). |
| card | A one-screen summary of the plan, shown for you to approve. Its 8-character **hash** names it. |
| receipt | A record the gate writes for each covered run: command, input fingerprints, exit status, and outputs. |
| gap | Something nobody could check. Shown as a gap, never as a pass. |

## Start simple, add depth as needed

| If you want to… | Start here |
|---|---|
| Install and run one planned, approved, verified analysis in 10 minutes | [Quickstart](docs/start/first-plan.md) (and [Installation](docs/installation.md) for host details) |
| Understand each step of the core loop | [Plan](docs/plan.md) · [Approve](docs/approve.md) · [Verify](docs/verify.md) · [Hand off](docs/handoff.md) · [Walkthrough](docs/walkthrough.md) |
| Adopt features incrementally (plain repo, `.living/` memory, or R/Python packages) | [Usage tiers & guides](docs/usage.md) · [Develop a package](docs/guides/develop-a-package.md) |
| Structure scientific validation from implementation through reproducibility | [Validation recipes (4-layer L1–L4)](docs/validation-recipes.md) |
| Look up typed commands, all 22 skills, or gate internals | [Commands & reference](docs/commands.md) · [All 22 skills](docs/concepts/jobs.md) |

```{toctree}
:hidden:
:caption: Get started
:maxdepth: 1

Quickstart <docs/start/first-plan>
Installation <docs/installation>
Why it works this way <docs/why>
```

```{toctree}
:hidden:
:caption: The loop
:maxdepth: 1

1. Plan <docs/plan>
2. Approve <docs/approve>
3. Verify <docs/verify>
4. Hand off <docs/handoff>
Walkthrough <docs/walkthrough>
```

```{toctree}
:hidden:
:caption: Go deeper
:maxdepth: 1

Guides & usage tiers <docs/usage>
Concepts & limits <docs/concepts/jobs>
Commands & reference <docs/commands>
GitHub <https://github.com/mdmanurung/lucid-lab>
```
