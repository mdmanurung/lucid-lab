# Lucid Lab

**Use an LLM for analysis without handing it your judgement.**

Lucid Lab keeps analysis decisions with the researcher. Before a run it shows each consequential choice with its source. After a run it shows where the record departs from the approved plan, and it shows an unchecked item as a gap. Whether researchers decide better or faster with it was not tested.

It is a plugin for Claude Code, Codex, OpenCode and Antigravity. It includes [Mycelium](https://github.com/arjunrajlaboratory/mycelium) by the Mycelium Contributors (Arjun Raj Laboratory): project memory, analysis, review and reports. It also works in an ordinary repository.

## The loop

The agent proposes and runs. You decide what the analysis is. The record shows whether it ran that way.

| Step | You type | What happens |
|---|---|---|
| [Plan](docs/plan.md) | `/lucid-lab:grill <question>` | The agent writes a numbered plan. Each choice says who made it: you, the repository, or a labelled default. Nothing runs. |
| [Approve](docs/approve.md) | `approve` | You read one summary card and approve it. Until then the gate denies the runs the plan covers. |
| Run | ask the agent | The approved steps run. Each leaves a receipt: what ran, on which inputs, with what result. |
| [Verify](docs/verify.md) | `/lucid-lab:verify <hash>` | The receipts are compared with the plan. A planned run with no receipt shows as a gap, not a pass. |
| [Hand off](docs/handoff.md) | `/lucid-lab:handoff` | A short file tells the next session where you stopped. |

[Why it works this way](docs/why.md) explains the idea behind the loop. You can follow it with any tool, or by hand.

## What it does not promise

The approval gate denies a covered run that no approval names, of the command forms it reads. Runs it does not read are listed under [Limits](docs/approval-gate.md#limits): for example `make`, an unlisted `bash script.sh`, and a run you start in your own terminal. It is not a security boundary: an agent set on getting around it can. A run can match its plan and still be wrong science, because `verify` checks what ran, not whether the method is right.

## Install

Every host needs Python 3.12 or later.

```bash
# Claude Code
claude plugin marketplace add mdmanurung/lucid-lab
claude plugin install lucid-lab@lucid-lab

# Codex (CLI 0.160.0 or later; then trust the hooks, see "Codex hooks" below)
codex plugin marketplace add mdmanurung/lucid-lab
codex plugin add lucid-lab@lucid-lab

# Antigravity (CLI 1.6.0 or later)
agy plugin install /path/to/lucid-lab
```

OpenCode points its `skills` and `plugins` settings at a checkout. Updates, OpenCode, Antigravity App/IDE and older systems are in [Installation](docs/installation.md).

On Claude Code and Antigravity, a [task tracker](docs/reference/task-tracker.md) is on in every git or Mycelium project: it files requests that change files into `todo/` and keeps a lab notebook in `labbook/`. Type `tracker off` to stop it in a project. For the 1.0.0 release candidate, see [installation](docs/installation.md#the-100-release-candidate).

## Codex hooks

After `codex plugin add`, trust the fourteen Lucid Lab command hooks before the first task. Codex skips untrusted command hooks without warning inside the task.

Current Codex binds each hook approval to the installed plugin's contents. Repeat the review after every Lucid Lab upgrade or reinstall, including a downgrade or a reinstall of the same version.

**Where to approve (observed on Codex 0.169.0, one machine, November 2026).** Trusting the hooks in the terminal CLI's `/hooks` saved an incomplete approval. Afterwards `/hooks` may show the hooks as trusted while Codex still skips every one of them. So approve from the desktop app, in **Settings → Hooks** under **From Plugins**, and only the `lucid-lab@lucid-lab` hooks. The reliable check is the `hooks/list` request to `codex app-server`: every `lucid-lab@lucid-lab` hook must report `trustStatus` `trusted`. Initialized projects also tell the agent to look for the `SESSION HANDOFF PATH` line that SessionStart adds, and to warn you when it is missing.

**Approve after the first start, not right after installing (same observation).** The first desktop-app start after an install changed the installed plugin and voided earlier approval. So:

1. Fully quit the desktop app if it is running, then open it.
2. Trust the Lucid Lab hooks, and only those.
3. Fully quit and reopen the app, and restart any open Codex CLI sessions.
4. Confirm with `hooks/list` that the hooks are still trusted.

Keep the marketplace source on GitHub. With a local folder as the marketplace source, every desktop-app start re-copies the plugin, and any changed file voids the approval.

Update, then trust the hooks again:

```bash
codex plugin marketplace upgrade lucid-lab
codex plugin add lucid-lab@lucid-lab
codex plugin list --json
```

Run `codex update` if your CLI has no `/hooks`. In a repository that already uses Mycelium, open `/hooks` to see that the hooks are listed, then ask: Use `$lucid-lab:core` to migrate this existing Mycelium repository. Migration is idempotent, so it is safe to run again.

## The claim ledger

Lucid Lab strongly recommends the claim ledger, `.living/claims.json`, for analyses with several conclusions. It records each reviewed conclusion and marks it stale when its scripts, tables or data change. See [claim-ledger.md](skills/core/references/claim-ledger.md).

## Learn more

- [Documentation site](https://mdmanurung.github.io/lucid-lab/): the loop, one page per step.
- [Walkthrough](docs/walkthrough.md): one simulated study from question to checked result. [A worked example](docs/example.md) keeps the full real session.
- [Commands](docs/commands.md): every typed command and skill. The [jobs page](docs/concepts/jobs.md) maps all 22 skills to what they are for.
- [Development](docs/development.md) and [Decisions](docs/decisions.md): tests, releases, and choices that still bind.

## Citation

Citation metadata is in `CITATION.cff`. DOI: `TODO-DOI`.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md). MIT, see [LICENSE](LICENSE). The `.living/` knowledge layer, conventions, and absorbed living-repository skills incorporate [Mycelium](https://github.com/arjunrajlaboratory/mycelium) by the Mycelium Contributors (Arjun Raj Laboratory), MIT; its notice is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The bundled analysis template keeps Mycelium's MIT notice in [MYCELIUM_LICENSE](skills/new-analysis/templates/MYCELIUM_LICENSE). Skills adapted from Matt Pocock's MIT-licensed skills carry his notice in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
