# Installation

Install once, then choose which projects use the approval gate. All four hosts get the same skills. Planning with `grill` needs no gate setup. Then follow [your first plan](start/first-plan.md).

Needs Python 3.12 or later on every host (see [Requirements](#requirements)).

::::{tab-set}

:::{tab-item} Claude Code

```bash
claude plugin marketplace add mdmanurung/mycelium-extra
claude plugin install mycelium-extra@mycelium-extra
```

Restart Claude Code, then run `/mycelium-extra:grill <task>`.

- Project-local install: add `--scope local`.
- Try a local checkout without installing: `claude --plugin-dir /absolute/path/to/mycelium-extra`. Claude caches plugins by manifest version, so use this to test edits.
- Update: `claude plugin marketplace update mycelium-extra`, then `claude plugin update mycelium-extra@mycelium-extra`, then a new session.
:::

:::{tab-item} Codex

Needs Codex CLI 0.160.0 or later.

```bash
codex plugin marketplace add mdmanurung/mycelium-extra
codex plugin add mycelium-extra@mycelium-extra
```

Then open `/hooks`, trust every Mycelium Extra hook (fourteen entries on five events), fully exit Codex and start a new task. Run `$mycelium-extra:grill <task>`. `/hooks` is a CLI command; the desktop app has no such trust step.

Update with `codex plugin marketplace upgrade mycelium-extra` and `codex plugin add mycelium-extra@mycelium-extra`, then trust the hooks again: the plugin path and its trust record can change.

A marketplace added from a local checkout (`codex plugin marketplace add /path/to/mycelium-extra`) has no upgrade step: `marketplace upgrade` stops with "not configured as a Git marketplace". Run only `codex plugin add mycelium-extra@mycelium-extra`; it copies the checkout's current version. The copy takes the whole folder, untracked files included, so remove old agent worktrees under `.claude/worktrees/` first.
:::

:::{tab-item} OpenCode

OpenCode V2 loads skills and plugins from configured folders, so point both at a checkout. In `~/.config/opencode/opencode.json(c)`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["/absolute/path/to/mycelium-extra/opencode"],
  "skills": ["/absolute/path/to/mycelium-extra/skills", "/absolute/path/to/mycelium-extra/mycelium/skills"]
}
```

Start a new session and run `/mycelium-extra:grill <task>`. To update, pull the checkout and start a new session.

- Keep each skill folder inside the checkout: skills call `../../hooks/mxpy` relative to themselves. If you copy the plugin folder, pass `{ "package": ".../opencode", "options": { "root": "/path/to/mycelium-extra" } }`.
- The plugin is inert in repositories without `.mycelium-extra/gate.json`. When the gate cannot answer, it adds a gate-error note and lets the call through, unless `gate.json` sets `"on_error": "deny"`.
- Qualified on OpenCode 2.0.32. Receipts record the shell tool's exit code; a result with none is recorded `unknown` and verification reports a gap.
:::

:::{tab-item} Antigravity

Needs Antigravity CLI (`agy`) 1.6.0 or later, or Antigravity App / IDE.

```bash
agy plugin install /absolute/path/to/mycelium-extra
```

- Project-local install: add `--workspace` (installs under `.agents/plugins/mycelium-extra`). For Antigravity App or IDE, place or symlink the checkout at `.agents/plugins/mycelium-extra` (workspace) or `~/.gemini/config/plugins/mycelium-extra` (global), or register it in `plugins.json`.
- Check the manifest with `agy plugin validate /absolute/path/to/mycelium-extra`. (Omit `--strict`: it reports non-error warnings for Claude Code's `hooks/hooks.json` and four long `SKILL.md` files.)
- Start a new session and run `grill <task>`.
:::

::::

![Claude Code uses a marketplace plugin, Codex uses its plugin plus enabled and trusted hooks, and OpenCode points skills and plugins to a checkout. Python is shared, but host capabilities differ.](figures/host-routes.svg)

Pick the matching host tab below, then check that its hooks are active. The compatibility table describes differences; shared skills do not imply identical host evidence.

## Requirements

The versions each requirement rests on, with the file that states each, are on the [platform page](reference/platform.md).

- **Python 3.12 or later.** Skill commands run through `hooks/mxpy` (no `.sh` suffix, so Mycelium's post-action detector ignores it). Hooks run through `hooks/py.sh`, which hands over to it and uses `MYCELIUM_EXTRA_PYTHON` if set, else `python3` when it is 3.12 or later (hooks skip that probe), else the newest `python3.N` on `PATH`. On RHEL 8, `python3` is 3.6 but `python3.12` usually exists. Set `MYCELIUM_EXTRA_PYTHON` to choose one.
- **Scientific checks** use the tools for the files you have: R with scilintr, Python scilintr, or h5py for H5AD. A missing tool is reported as a gap, never as a pass. On a cluster, record where they are with `gate_init.py --tools` (see [Verification](verification.md)).
- **Independent plan review** needs a Codex CLI and a connected Biomni MCP in a Claude Code, OpenCode or Antigravity session. Missing reviewers are reported unavailable, and a packet leaves the machine only after you agree.

## With lucid-coder

lucid-coder is optional. When it is installed, Extra uses it in nine places and never edits its files:

- **Environment.** `/lucid-coder:align` writes `lucid-coder.yaml` at the repository root: the conda, pixi or uv environment and its `Rscript` and `python`. `new-analysis` uses those paths in the Snakefile, `grill` names the environment in the plan's Evidence, and `init --diagnose` shows whether the paths exist. Without the file, the Snakefile uses the names on `PATH`.
- **Setup.** `repo-setup` runs `/lucid-coder:align` after laying out the repository.
- **Step stubs.** R, Python, qmd and marimo stubs follow lucid-coder's layout: a Purpose, Run, Inputs and Outputs header, parameters first, a seed, and notebooks that read tables a script wrote.
- **Figures.** `plot-first` and `analysis-report` defer to lucid-coder's `figure-style` for theme, palette and size; Extra's integrity rules still apply.
- **Single-cell exploration.** `plot-first` points AnnData exploration at lucid-coder's `sc-qc` and `sc-embed`.
- **Contracts.** `grill` reads `contracts/<analysis>.yaml` through `contract.js asks` and `status`; each field still set to `ask` becomes a `user` question, and `data-contract-check` translates an approved contract.
- **Learned rules.** `verify report` and the `analysis-report` scan name the active learned rules that apply (`rules.js list`), as info. Extra reports them and does not enforce them; lucid-coder stays their authority.
- **Knobs.** lucid-coder keeps every changeable value of a script in one `UPPER_SNAKE` block after the header. `verify knobs <script>` lists them, `grill` turns each impactful one into an `inherited:` plan row for your one-line confirm, and `verify report` lists any knob of a planned script that no plan Choice names (info, not enforced).
- **Threshold lint.** A threshold finding in a planned script is info, not a block, when every number on its line appears in a plan Choice: the plan approved it.

## With lucid-writer

lucid-writer is optional. It sets how prose reads and how strongly a claim is worded. Extra never edits its files, and Extra's checks work without it.

- **Report prose.** When lucid-writer is installed, `analysis-report` loads it before it writes the Answer, the Question/Approach/Conclusion text and Key Findings. Then it runs `verify report <hash> --claims reports/<name>.qmd --resolve-citations` on the report. The evidence auditor agent is offered only when you ask for it.
- **Evidence files.** lucid-writer reads `provenance/verify-<hash>.md`, `outputs-<hash>.tsv`, `PROVENANCE.md` and `outputs/numbers.json`, and the run's `logs/decisions.tsv` (verify 0.31, columns `ts phase decision why evidence result plan_row source`). It reads the `status` of `manuscript-audit` (`pass`, `gap` or `block`) and never recomputes it. `tests/test_lucid_writer_contract.py` pins these names.

lucid-writer rewrites deliverables only. A format-fixed record keeps Extra's format.

| Deliverable (lucid-writer applies) | Format-fixed record (Extra's format) |
|---|---|
| Report `.qmd` prose | `HANDOFF.md` |
| Key Findings | `PLAN.md` and the grill brief |
| Manuscript text | `TRACKER.md` |
| | The `where` card |
| | Hook notices |

Extra's markers map to lucid-writer's when text moves from a record into a deliverable:

| Extra marker | lucid-writer marker |
|---|---|
| `unsupported: no inspected figure` | `[EVIDENCE NEEDED]` |
| `source data missing` | `[EVIDENCE NEEDED]` |
| `[BLANK: ...]` | `[EVIDENCE NEEDED]` |
| `unreproduced` (`verify reproduce`) | drop the sentence; `[EVIDENCE NEEDED]` if you keep it |
| `inconclusive` (`verify reproduce` or an `explain` line) | word it as a description, add `[AUTHOR CHECK]` |
| An `explain` factor with `unsupported: no inspected figure` (a third cell starting `inconclusive` is the line above) | `[EVIDENCE NEEDED]` |

Keep the Extra marker in the record. Use the lucid-writer marker only in the deliverable. A choice the decision log does not show is not reported as a method; a decision row with no plan row blocks `verify`, so it is fixed before the text moves.

## Mycelium is included

Extra is tested against Mycelium 0.9.3 and 0.11.0; 0.11.0 is the copy it ships.

Since 2.0.0 this one plugin ships [Mycelium](https://github.com/arjunrajlaboratory/mycelium) 0.11.0 in `mycelium/`. Its skills are `/mycelium-extra:core`, `analyze`, `review`, `report`, `ideas`, `ingest`, `transfer`, `develop`, `codex-review` and `lifecycle-audit`.

If you installed the separate Mycelium plugin before, move each project across, then remove it:

1. In every Mycelium repository, run `/mycelium-extra:core migrate` (`init` stops on a repository that already has `.living/`). It points `.mycelium/plugin-root` and the hooks in `.claude/settings.local.json` at this plugin. A hook command you edited by hand is kept; change its path yourself.
   If it ends with `Refusing symlinked managed path: …/.claude`, your project is already migrated: only the last, global memory step failed. It happens when `~/.claude` is a symlink; the script's `--skip-memory` option leaves that step out.
2. Uninstall the old plugin: `claude plugin uninstall mycelium@mycelium`, and `codex plugin remove mycelium@mycelium` on Codex.

Do step 1 before step 2. A project that still points at a removed plugin has hooks that fail.

## The task tracker is on after install

On Claude Code and Antigravity, a task tracker runs in every git or Mycelium project, with or without `init`. At your first file change it writes `todo/`, `labbook/` and `.mycelium-extra/tasks/`. Type `tracker off` to stop it in a project. See [task tracker](reference/task-tracker.md) for what it writes and how to remove it.

## The 1.0.0 release candidate

The plugin you install from GitHub is the development version. To use the 1.0.0 release candidate, clone the tag and add that folder as the marketplace:

```bash
git clone --branch v1.0.0-rc.1 https://github.com/mdmanurung/mycelium-extra mycelium-extra-rc1
claude plugin marketplace add ./mycelium-extra-rc1
```

## Host compatibility

| Feature | Claude Code | Codex 0.160.0+ | OpenCode V2 | Antigravity |
|---|---|---|---|---|
| Skills | Supported | Supported | Supported | Supported |
| `analysis-report artifact` | Supported | Prints a note, builds nothing | Prints a note, builds nothing | Supported |
| `explore` and `--session` in `grill`, `verify` and `track-changes` | Use this session | All sessions of the last 7 days by default | All sessions of the last 7 days by default | Use this session (`$ANTIGRAVITY_CONVERSATION_ID`) where set; last 7 days otherwise |
| `handoff test` | Fresh subagent reads the file | Prints the prompt | Prints the prompt | Fresh subagent reads the file |
| Independent plan review | Leads Codex + Biomni | Engineering critique only | Leads Codex + Biomni when both are available | Leads Codex + Biomni when both are available |
| `init`, approval gate, pinned inputs, exploration | Supported | Needs enabled and trusted hooks | Supported | Supported |
| Receipts and verification | Exit status from hook events | Exit status `unknown`: a verification gap | Exit status from the shell result | Exit status from transcript or conversation store; `unknown` when absent |
| Gate state protection | Shell and file-edit tools | Shell and `apply_patch` | `shell`, `edit`, `write`, `patch` | `run_command`, `write_file`, `edit_file`, `write_to_file`, `replace_file_content`, `multi_replace_file_content`, `apply_patch` |
| Task tracker and lab notebook | On by default | Not available | Not available | On by default |

Codex's post hook gives the command's output without an exit code. The gate records `unknown` and never infers success from output. Standalone skill copies have no hooks.

## Troubleshooting

- **Skills missing:** confirm the plugin is enabled and restart the host.
- **A hook names a missing cache path:** refresh the installation and restart. Do not paste a cache path into a project.
- **A run is blocked:** read the pending plan and approve its displayed hash. If pinned inputs changed, check them and show a revised plan. See [the approval gate](approval-gate.md).
- **Verification gaps:** read the report's missing evidence before re-running anything. See [Skills](skills.md#verify).
