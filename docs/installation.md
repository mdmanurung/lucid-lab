# Installation

Install once, then choose which projects use the approval gate. All four hosts get the same skills. Planning with `grill` needs no gate setup. Then follow [your first plan](start/first-plan.md).

Needs Python 3.12 or later on every host (see [Requirements](#requirements)).

::::{tab-set}

:::{tab-item} Claude Code

```bash
claude plugin marketplace add mdmanurung/lucid-lab
claude plugin install lucid-lab@lucid-lab
```

Restart Claude Code, then run `/lucid-lab:grill <task>`.

- Project-local install: add `--scope local`.
- Try a local checkout without installing: `claude --plugin-dir /absolute/path/to/lucid-lab`. Claude caches plugins by manifest version, so use this to test edits.
- Update: `claude plugin marketplace update lucid-lab`, then `claude plugin update lucid-lab@lucid-lab`, then a new session.
:::

:::{tab-item} Codex

Needs Codex CLI 0.160.0 or later.

```bash
codex plugin marketplace add mdmanurung/lucid-lab
codex plugin add lucid-lab@lucid-lab
```

Then fully quit the Codex desktop app if it is running and open it again. Trust every Lucid Lab hook (fourteen entries on five events) from the desktop app, fully exit Codex and start a new task. Run `$lucid-lab:grill <task>`. You can inspect the hooks with `/hooks` in the CLI, but on Codex 0.169.0 approving there saved an incomplete approval that still skipped them.

Update with `codex plugin marketplace upgrade lucid-lab` and `codex plugin add lucid-lab@lucid-lab`, then trust the hooks again: the plugin path and its trust record can change.

A marketplace added from a local checkout (`codex plugin marketplace add /path/to/lucid-lab`) has no upgrade step: `marketplace upgrade` stops with "not configured as a Git marketplace". Run only `codex plugin add lucid-lab@lucid-lab`; it copies the checkout's current version. The copy takes the whole folder, untracked files included, so remove old agent worktrees under `.claude/worktrees/` first.
:::

:::{tab-item} OpenCode

OpenCode V2 loads skills and plugins from configured folders, so point both at a checkout. In `~/.config/opencode/opencode.json(c)`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugins": ["/absolute/path/to/lucid-lab/opencode"],
  "skills": ["/absolute/path/to/lucid-lab/skills"]
}
```

Start a new session and run `/lucid-lab:grill <task>`. To update, pull the checkout and start a new session.

- Keep each skill folder inside the checkout: skills call `../../hooks/llpy` relative to themselves. If you copy the plugin folder, pass `{ "package": ".../opencode", "options": { "root": "/path/to/lucid-lab" } }`.
- The plugin is inert in repositories without `.lucid-lab/gate.json`. When the gate cannot answer, it adds a gate-error note and lets the call through, unless `gate.json` sets `"on_error": "deny"`.
- Qualified on OpenCode 2.0.32. Receipts record the shell tool's exit code; a result with none is recorded `unknown` and verification reports a gap.
:::

:::{tab-item} Antigravity

Needs Antigravity CLI (`agy`) 1.6.0 or later, or Antigravity App / IDE.

```bash
agy plugin install /absolute/path/to/lucid-lab
```

- Project-local install: add `--workspace` (installs under `.agents/plugins/lucid-lab`). For Antigravity App or IDE, place or symlink the checkout at `.agents/plugins/lucid-lab` (workspace) or `~/.gemini/config/plugins/lucid-lab` (global), or register it in `plugins.json`.
- Check the manifest with `agy plugin validate /absolute/path/to/lucid-lab`. (Omit `--strict`: it reports non-error warnings for Claude Code's `hooks/hooks.json` and two long `SKILL.md` files.)
- Start a new session and run `grill <task>`.
:::

::::

![Claude Code uses a marketplace plugin, Codex uses its plugin plus enabled and trusted hooks, and OpenCode points skills and plugins to a checkout. Python is shared, but host capabilities differ.](figures/host-routes.svg)

Pick the matching host tab below, then check that its hooks are active. The compatibility table describes differences; shared skills do not imply identical host evidence.

## Requirements

The versions each requirement rests on, with the file that states each, are on the [platform page](reference/platform.md).

- **Python 3.12 or later.** Skill commands run through `hooks/llpy` (no `.sh` suffix, so Mycelium's post-action detector ignores it). Hooks run through `hooks/py.sh`, which hands over to it and uses `LUCID_LAB_PYTHON` if set, else `python3` when it is 3.12 or later (hooks skip that probe), else the newest `python3.N` on `PATH`. On RHEL 8, `python3` is 3.6 but `python3.12` usually exists. Set `LUCID_LAB_PYTHON` to choose one.
- **Scientific checks** use the tools for the files you have: R with scilintr, Python scilintr, or h5py for H5AD. A missing tool is reported as a gap, never as a pass. On a cluster, record where they are with `gate_init.py --tools` (see [Verification](verification.md)).
- **Independent plan review** needs a Codex CLI and a connected Biomni MCP in a Claude Code, OpenCode or Antigravity session. Missing reviewers are reported unavailable, and a packet leaves the machine only after you agree.

## With lucid-coder

lucid-coder is optional. When it is installed, Lucid Lab uses it and never edits its files. Use a copy that knows the Lucid Lab name: an older one does not detect `.lucid-lab/`.

- **Environment.** `/lucid-coder:align` writes `lucid-coder.yaml` at the repository root: the conda, pixi or uv environment and its `Rscript` and `python`. `new-analysis` uses those paths in the Snakefile, `grill` names the environment in the plan's Evidence, and `init --diagnose` shows whether the paths exist. Without the file, the Snakefile uses the names on `PATH`.
- **Setup.** `init repo` runs `/lucid-coder:align` after laying out the repository.
- **Step stubs.** R, Python, qmd and marimo stubs follow lucid-coder's layout: a Purpose, Run, Inputs and Outputs header, parameters first, a seed, and notebooks that read tables a script wrote. A pipeline-skill stub finds lucid-coder's folder at run time; `LUCID_CODER_ROOT` overrides it.
- **Figures.** `report` defers to lucid-coder's `figure-style` for theme, palette and size; Lucid Lab's integrity rules still apply.
- **Contracts.** `grill` reads `contracts/<analysis>.yaml` through `contract.js asks` and `status`; each field still set to `ask` becomes a `user` question, and `data-contract-check` translates an approved contract. The `data-contract-check` checker accepts the schema ids `lucid-lab.data_contract.v1` and `mycelium-extra.data_contract.v1`. A `mycelium.data_contract.v1` contract runs only in `skills/core/scripts/data_contract_check.py`.
- **Learned rules.** `verify report` and the `report` scan name the active learned rules that apply (`rules.js list`), as info. Lucid Lab reports them and does not enforce them; lucid-coder stays their authority.
- **Knobs.** lucid-coder keeps every changeable value of a script in one `UPPER_SNAKE` block after the header. `verify knobs <script>` lists them, `grill` turns each impactful one into an `inherited:` plan row for your one-line confirm, and `verify report` lists any knob of a planned script that no plan Choice names (info, not enforced).
- **Threshold lint.** A threshold finding in a planned script is info, not a block, when every number on its line appears in a plan Choice: the plan approved it.

## With lucid-writer

lucid-writer is optional. It sets how prose reads and how strongly a claim is worded. Lucid Lab never edits its files, and Lucid Lab's checks work without it.

- **Report prose.** When lucid-writer is installed, `report` loads it before it writes the Answer, the Question/Approach/Conclusion text and Key Findings. Then it runs `verify report <hash> --claims reports/<name>.qmd --resolve-citations` on the report. The evidence auditor agent is offered only when you ask for it.
- **Evidence files.** lucid-writer reads `provenance/verify-<hash>.md`, `outputs-<hash>.tsv`, `PROVENANCE.md` and `outputs/numbers.json`, and the run's `logs/decisions.tsv` (verify 0.31, columns `ts phase decision why evidence result plan_row source`). It reads the `status` of `verify manuscript` (`pass`, `gap` or `block`) and never recomputes it. `tests/test_lucid_writer_contract.py` pins these names.

lucid-writer rewrites deliverables only. A format-fixed record keeps Lucid Lab's format.

| Deliverable (lucid-writer applies) | Format-fixed record (Lucid Lab's format) |
|---|---|
| Report `.qmd` prose | `HANDOFF.md` |
| Key Findings | `PLAN.md` and the grill brief |
| Manuscript text | `TRACKER.md` |
| | The `where` card |
| | Hook notices |

Lucid Lab's markers map to lucid-writer's when text moves from a record into a deliverable:

| Lucid Lab marker | lucid-writer marker |
|---|---|
| `unsupported: no inspected figure` | `[EVIDENCE NEEDED]` |
| `source data missing` | `[EVIDENCE NEEDED]` |
| `[BLANK: ...]` | `[EVIDENCE NEEDED]` |
| `unreproduced` (`verify reproduce`) | drop the sentence |
| `inconclusive` (`verify reproduce` or an `explain` line) | word it as a description, add `[AUTHOR CHECK]` |
| An `explain` factor with `unsupported: no inspected figure` (a third cell starting `inconclusive` is the line above) | `[EVIDENCE NEEDED]` |

Keep the Lucid Lab marker in the record. Use the lucid-writer marker only in the deliverable. A choice the decision log does not show is not reported as a method; a decision row with no plan row blocks `verify`, so it is fixed before the text moves.

## Mycelium is included

Lucid Lab is tested against Mycelium 0.9.3 and 0.11.0; 0.11.0 is the copy it ships.

Lucid Lab integrates [Mycelium](https://github.com/arjunrajlaboratory/mycelium) 0.11.0 directly under `skills/` and `network/conventions/`. Its `.living/` skills are `/lucid-lab:core`, `analyze`, `review`, `ingest`, `transfer`, and `codex-review` (with `harden`, `report`, and `ideas` merged into Lucid Lab's skills).

## Upgrading from Mycelium or mycelium-extra

This applies to `mycelium@mycelium` (the separate Mycelium plugin) and `mycelium-extra@mycelium-extra` (this plugin's old name). Migrate every project before you remove the old plugin. A project that still points at a removed plugin has hooks that fail.

1. Install `lucid-lab` with the steps for your host above. On Codex, trust the new hooks from the desktop app, as described under Codex above. On OpenCode, point `plugins` and `skills` at the new checkout and delete any entry under `mycelium/`.
2. In every repository that used either plugin, run `/lucid-lab:core migrate` (Codex: `$lucid-lab:core migrate`). From a checkout, one command covers every repository under a folder: `/path/to/lucid-lab/hooks/ll migrate --scan <parent-dir>`. Add `--dry-run` to see the changes first.
3. Read its output. It exits 0 when done, 1 when something needs you, and 2 when the path has nothing to migrate. A `NEEDS YOU` line names a file or hook to fix by hand. When a legacy file differs from the new one, the legacy folder is kept. A `WARNING` line names an old plugin still installed, or a command that names a retired skill, such as `/mycelium:develop`.
4. Remove the old plugin and, for `mycelium-extra`, its marketplace:

```bash
# Claude Code
claude plugin uninstall mycelium@mycelium
claude plugin uninstall mycelium-extra@mycelium-extra
claude plugin marketplace remove mycelium-extra

# Codex
codex plugin remove mycelium@mycelium
codex plugin remove mycelium-extra@mycelium-extra
codex plugin marketplace remove mycelium-extra
```

Run only the lines for the plugins you have.

Until a repository is migrated, a `.mycelium-extra/gate.json` in it is not read, so **the approval gate is off there**. Lucid Lab says so on your prompt and on tool calls. It denies the tool call when that old file sets `on_error` to `deny`, or `preset` to `strict` with no `on_error`; run `migrate` in your own terminal then.

The environment variables are now `LUCID_LAB_PYTHON` and `LUCID_LAB_EXPLORE`. The old names `MYCELIUM_EXTRA_PYTHON` and `MYCELIUM_EXTRA_EXPLORE` are still read. Rename them in your shell profile and `~/.claude/settings.json` when convenient.

## The task tracker is on after install

On Claude Code and Antigravity, a task tracker runs in every git or Mycelium project, with or without `init`. At your first file change it writes `todo/`, `labbook/` and `.lucid-lab/tasks/`. Type `tracker off` to stop it in a project. See [task tracker](reference/task-tracker.md) for what it writes and how to remove it.

## The 1.0.0 release candidate

The plugin you install from GitHub is the development version. To use the 1.0.0 release candidate, clone the tag `v1.0.0-rc.1` and add that folder as the marketplace:

```bash
git clone --branch v1.0.0-rc.1 https://github.com/mdmanurung/lucid-lab lucid-lab-rc1
claude plugin marketplace add ./lucid-lab-rc1
```

## Host compatibility

| Feature | Claude Code | Codex 0.160.0+ | OpenCode V2 | Antigravity |
|---|---|---|---|---|
| Skills | Supported | Supported | Supported | Supported |
| `report artifact` | Supported | Prints a note, builds nothing | Prints a note, builds nothing | Supported |
| `explore` and `--session` in `grill`, `verify` and `track-changes` | Use this session | All sessions of the last 7 days by default | All sessions of the last 7 days by default | Use this session (`$ANTIGRAVITY_CONVERSATION_ID`) where set; last 7 days otherwise |
| `handoff test` | Fresh subagent reads the file | Prints the prompt | Prints the prompt | Fresh subagent reads the file |
| Independent plan review | Leads Codex + Biomni | Engineering critique only | Leads Codex + Biomni when both are available | Leads Codex + Biomni when both are available |
| `init`, approval gate, pinned inputs, exploration | Supported | Needs enabled and trusted hooks | Supported | Supported |
| Receipts and verification | Exit status from hook events | Exit status `unknown`: a verification gap | Exit status from the shell result | Exit status from transcript or conversation store; `unknown` when absent |
| Gate state protection | Shell and file-edit tools | Shell and `apply_patch` | `shell`, `edit`, `write`, `patch` | `run_command`, `write_file`, `edit_file`, `write_to_file`, `replace_file_content`, `multi_replace_file_content`, `apply_patch` |
| Task tracker and lab notebook | On by default | Off, but writes into `.lucid-lab/tasks/` are still refused | Not available | On by default |

Codex's post hook gives the command's output without an exit code. The gate records `unknown` and never infers success from output. Standalone skill copies have no hooks.

## Troubleshooting

- **Skills missing:** confirm the plugin is enabled and restart the host.
- **A hook names a missing cache path:** refresh the installation and restart. Do not paste a cache path into a project.
- **A run is blocked:** read the pending plan and approve its displayed hash. If pinned inputs changed, check them and show a revised plan. See [the approval gate](approval-gate.md).
- **Verification gaps:** read the report's missing evidence before re-running anything. See [verify reference](reference/skills/verify.md).
