# Lucid Lab

**Use an LLM for analysis without handing it your judgement.** The agent proposes and runs. You decide what the analysis is. The record shows whether it ran that way.

Lucid Lab keeps analysis decisions with the researcher. Before a run it shows each consequential choice with its source. After a run it shows where the record departs from the approved plan, and it shows an unchecked item as a gap. Whether researchers decide better or faster with it was not tested.

It is a plugin for Claude Code, Codex, OpenCode and Antigravity. It includes [Mycelium](https://github.com/arjunrajlaboratory/mycelium) by the Mycelium Contributors (Arjun Raj Laboratory): project memory, analysis, review and reports. It also works in an ordinary repository.

![A researcher states a question, an agent proposes a sourced plan, the researcher approves, covered work leaves records, and verification compares the records with the plan.](docs/figures/overview.svg)

## Before you start

You need an AI coding agent: Claude Code, Codex, OpenCode or Antigravity. You type to it in a terminal, inside your project folder, which should be a git repository. The plugin works with any language: an R script with DESeq2 goes through the same loop as the Python in the examples.

Five words recur on every page:

| Word | Means |
|---|---|
| gate | A check that runs before each command the agent tries, and denies a covered run that no approved plan names. |
| plan | A numbered table of steps, each choice marked with who made it. |
| card | A one-screen summary of the plan, shown for you to approve. Its 8-character **hash** names it. |
| receipt | A record the gate writes for each covered run: command, input files, exit status. |
| gap | Something nobody could check. Shown as a gap, never as a pass. |

## The loop

Each step has one page. Read them in order the first time.

| Step | You type | What you get |
|---|---|---|
| [Plan](docs/plan.md) | `/lucid-lab:grill <question>` | A numbered plan. Every choice names who made it. Nothing runs. |
| [Approve](docs/approve.md) | `approve` | One card to read. Until you approve, the gate denies covered runs. |
| [Verify](docs/verify.md) | `/lucid-lab:verify <hash>` | The run record set against the plan. Anything unchecked is a gap. |
| [Hand off](docs/handoff.md) | `/lucid-lab:handoff` | A short file the next session starts from. |

Between Approve and Verify, you ask the agent to run the approved steps, as you would without the plugin. [Why it works this way](docs/why.md) gives the reasoning; the [walkthrough](docs/walkthrough.md) runs the whole loop on one simulated study.

## Install

Claude Code:

```bash
claude plugin marketplace add mdmanurung/lucid-lab
claude plugin install lucid-lab@lucid-lab
```

Codex (CLI 0.160.0 or later). Then trust every Lucid Lab hook from the Codex desktop app (the terminal `/hooks` can save an incomplete approval) and start a new task:

```bash
codex plugin marketplace add mdmanurung/lucid-lab
codex plugin add lucid-lab@lucid-lab
```

OpenCode: point both settings at a checkout, in `~/.config/opencode/opencode.json(c)`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["/absolute/path/to/lucid-lab/opencode"],
  "skills": ["/absolute/path/to/lucid-lab/skills"]
}
```

Every host needs Python 3.12 or later. If your system `python3` is older (on RHEL 8 it is 3.6), set `LUCID_LAB_PYTHON=python3.12` in your shell profile before you start the host. Restart the host after installing.

Antigravity (`agy` 1.6.0 or later):

```bash
agy plugin install /absolute/path/to/lucid-lab
```

On Claude Code and Antigravity, a task tracker is on from the start. In any git or Mycelium project it files requests that change files into `todo/` and keeps a lab notebook in `labbook/`. Type `tracker off` to stop it in a project.

### Migrating from Mycelium or `mycelium-extra`

If a repository was initialized under `mycelium` or `mycelium-extra`, upgrade it in place with:

```bash
./hooks/ll migrate --repo . --dry-run
./hooks/ll migrate --repo .
```

Pass `--scan <parent-dir>` to migrate all repositories under a folder.

## Your first ten minutes

Claude Code, OpenCode and Antigravity use `/lucid-lab:<skill>`. Codex uses `$lucid-lab:<skill>`. Script-backed subcommands also run via `./hooks/ll <command>`.

1. Run `/lucid-lab:init` once in your repository (optionally with `--preset standard|strict|minimal`). It turns on the gate by writing `.lucid-lab/gate.json`, and changes nothing else.
2. Run `/lucid-lab:grill <your question>`. Answer its questions; it ends with a plan and a card.
3. Type `approve` as your whole message.
4. Ask the agent to run the plan, for example `Run steps 1 to 3 of the approved plan.` If a run is denied, the message says why; ask grill for a changed plan rather than working around it.
5. Run `/lucid-lab:verify <hash>`, with the hash from the card.

```{toctree}
:hidden:
:maxdepth: 1

docs/why
docs/plan
docs/approve
docs/verify
docs/handoff
docs/walkthrough
Reference <docs/commands>
Changelog <https://github.com/mdmanurung/lucid-lab/blob/main/CHANGELOG.md>
GitHub <https://github.com/mdmanurung/lucid-lab>
```
