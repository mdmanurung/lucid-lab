---
name: init
disable-model-invocation: true
description: Turn on the plan-approval gate, set up a new analysis or Python repo, or generate an interactive cluster setup wizard.
---

# Lucid Lab: Init

Initialize the repository or turn on the approval gate in one pass. Choose the mode from the user's request (`gate` by default, `repo` to lay out a new repository, `wizard` to generate an interactive bash script for human-only cluster setup). Adapted from Matt Pocock's wizard skill (MIT).

## 1. Check where you are

- Install the complete plugin, including hooks. In Codex, use CLI 0.160.0 or later, enable and trust the plugin hooks from the desktop app (on Codex 0.169.0 approval in the terminal `/hooks` was incomplete), and restart before relying on the gate. Standalone skills do not install hooks.
- Run a dry run from stdin, from the repository root, so Mycelium's hooks stay closed:

  ```bash
  <skill-dir>/../../hooks/llpy - --dry-run < <skill-dir>/scripts/gate_init.py
  ```

  Running the script by path opens Mycelium's post-action cycle, so never do that.
- If it prints `already gated`, report the effective config and stop. Changing an existing gate is the user's call: they edit `gate.json` by hand. Do not offer to loosen it.

## 2. Pick what to gate

- The defaults gate scripts under `analysis/**` and `nbs/**`, the commands `sbatch`, `snakemake`, and `nextflow`, and approvals last 24 hours.
- If the dry run prints `WARNING: none of gated_paths exist`, the defaults would gate no scripts. List the repository's top-level folders that hold analysis scripts, and ask the user one question: which of them to gate. Do not guess.
- Otherwise use the defaults unless the user asked for something else.

## 3. Turn it on

```bash
<skill-dir>/../../hooks/llpy - [--preset standard|strict|minimal] [--paths 'scripts/**' 'workflow/**'] [--commands sbatch snakemake] [--hours 24] [--harness default|supervised|airlock [--enforcement enforce|shadow]] < <skill-dir>/scripts/gate_init.py
```

Pass only the options that differ from the defaults; with none, `gate.json` is `{}`. `--harness <default|supervised|airlock>` (optional `--enforcement enforce|shadow`, which requires `--harness`) creates `.lucid-lab/harness.json` only if absent — it works on both fresh init and an already-gated repo, never overwrites an existing `gate.json` or `harness.json` (use typed `mode harness ...` in chat to change `harness.json` later), and never commits.

## 3b. Find the linters (optional)

`verify` and the approval card run scilintr, and on a cluster neither `scilintr` nor an `Rscript` whose R has the `scilintr` package is usually on `PATH`. Run, from stdin as above, `<skill-dir>/../../hooks/llpy - --tools < <skill-dir>/scripts/gate_init.py` (on a gate that is already on it leaves `gate.json` alone; in a repository with no gate it also turns the gate on, so run init first). It looks at `$LL_SCILINTR`, `$LL_RSCRIPT`, then `PATH`, checks that each tool works, and writes `.lucid-lab/tools.json`. For one it cannot find, ask the user for its path (a venv's `bin/scilintr`; after `module load R`, `which Rscript`) and rerun with `--scilintr PATH` or `--rscript PATH`. Never install packages without asking.

## 3c. Diagnose (optional, read-only)

When the user asks why the gate seems off, or what this install can see, run `<skill-dir>/../../hooks/llpy - --diagnose < <skill-dir>/scripts/gate_init.py` (add `--plugin-root DIR` if it cannot find the plugin's `hooks/`). It writes nothing and reports the effective config (preset-merged, invalid values flagged), the hook registrations in `hooks/hooks.json`, `hooks/codex.json`, root `hooks.json`, and `opencode/` (`index.js` `--all` wiring and `package.json`), active mode state (`mode/repo.json`, `mode/<session>.json`, `off.json`, legacy `explore-grants/`), `.lucid-lab/harness.json` (schema, autonomy/enforcement, `parent_model` check), `.lucid-lab/models.json`, the Mycelium version, which of h5py, scilintr, Rscript and sacct are present, and the newest receipt's host and exit status and the last gate error. Pass its output on as printed, including its closing note: a registration or a `gate.json` does not prove the host has enabled or trusted the hooks. Do not combine it with options that write.

## 4. Report

- Any `note: Mycelium <version> is installed here...` line, passed on as printed: the `.living/` pointer names a Mycelium version Lucid Lab was not tested with. Do not act on it.
- The files it created or changed (`.lucid-lab/gate.json`, `.gitignore`, `.lucid-lab/harness.json` when `--harness` ran, and `tools.json` when `--tools` ran), the effective config, and which linters were found.
- The gate is live on the next tool call in any Claude Code, Codex, OpenCode or Antigravity session that loaded and enabled this plugin's hooks at start (OpenCode: the `opencode/` plugin directory in `plugins`, see the installation page); a session started before the plugin was installed needs a restart.
- How to use it: a grill plan that ends with `Plan status: READY` or `READY_WITH_ASSUMPTIONS` shows a card with `approve plan <hash>`; typing `approve` (or that line) allows the runs it names for `approval_hours`; a bare `approve` takes the card shown last. Type `mode explore` (or `mode explore <plan hash>` for a bounded detour, `mode mindful` to return, `mode status` / `mode preview` to inspect) for ungated exploratory runs without `LUCID_LAB_EXPLORE=1` prefixes (legacy `allow explore` remains supported). Type `mode harness <default|supervised|airlock|enforce|shadow>` to adjust Mindful autonomy and enforcement in `.lucid-lab/harness.json` without editing JSON.
- Offer to commit `.gitignore`; `.lucid-lab/` itself stays untracked.

## 5. Mode `repo`: Lay out a new repository

Use when the user asks to set up a new repository (analysis repository or Python package). Show each command and wait for a yes before running it; stop at the first failure.

- **Analysis repository**: `git init` if needed, run `/lucid-lab:core living-init` (it owns `.living/`, `MYCELIUM.md`, `CLAUDE.md`, `AGENTS.md`, `data/`, `analysis/`), then run `init` (gate mode, `--preset standard|strict|minimal`).
- **Package repository (R or Python)**: before scaffolding a new package, follow [../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md) (Tips 1–4, 10): confirm with the user that a primary-source registry/literature search proved the gap (Tip 1), contributing upstream was ruled out (Tip 2), and the deliverable is a reusable tool with a minimum testable claim and maintenance capacity rather than a one-study pipeline (`new-analysis`, Tips 3–4); mark newly scaffolded packages `experimental` until Stage 3–5 validation and clean-environment CI pass (Tip 10). For Python, warn that `cookiecutter gh:ericmjl/cookiecutter-python-project` needs network access, `cookiecutter`, and `git`/`gh` config; run it, `cd` into the folder, and run `init` only if analyses will also run there.
- **Style and environment**: run `/lucid-coder:align` to write `lucid-coder.yaml`; optionally set `step_format` (`R`, `py`, `ipynb`, `qmd`, `marimo`) in `.lucid-lab/gate.json`; end with `bash analysis/<name>/run.sh -n` + `/lucid-lab:grill` (analysis) or `pixi run test` + `pixi run lint` (package).

## 6. Mode `wizard`: Cluster setup wizard

Use when the user needs an interactive bash script for human-only setup (SLURM account/partition, conda/pixi/uv install, controlled-access downloads with checksums, API keys, first-time auth).

- Copy `templates/template.sh` to `setup/<topic>.sh` at the project root (never under gated `analysis/` or `nbs/`); keep helper library above `# STAGES:` untouched (`references/helpers.md`, `references/stages.md`).
- Every irreversible step sits behind `confirm`; secrets use `ask_secret` and go only to mode-600 files outside the repo or gitignored paths, never `log_setup`.
- Confirm the ordered stage list with the user first, author one `stage` per step (`TOTAL_STAGES`, `SETUP_LOG=analysis/<name>/logs/SETUP.md`), verify `bash -n setup/<topic>.sh` (and `shellcheck` if available), and hand off `bash setup/<topic>.sh` (never set `LL_WIZARD_YES=1` in real runs).

## 7. Mode `migrate`: Upgrade legacy Mycelium or `mycelium-extra` repos

Use when upgrading an existing Mycelium or `mycelium-extra` repository to `lucid-lab`. Runs idempotently (`<skill-dir>/../../hooks/ll migrate --dry-run`, then `<skill-dir>/../../hooks/ll migrate [--repo . | --scan <parent-dir>]`): moves/merges `.mycelium-extra/` -> `.lucid-lab/` and `.mycelium-extra-artifacts/` -> `.lucid-lab-artifacts/`, updates `.gitignore` and state schema IDs, runs bundled Mycelium's `.living/` backfill, points `.mycelium/plugin-root` at `<plugin-root>`, and rewrites `/mycelium:` / `/mycelium-extra:` skill commands in `CLAUDE.md`, `AGENTS.md`, and `MYCELIUM.md` to `/lucid-lab:<skill>`.

Exit 1 means something needs the user: fix every `NEEDS YOU` line before the old plugin is uninstalled. Exit 2 means nothing to migrate. For `.living/`-only updates, run `<skill-dir>/../../hooks/llpy <skill-dir>/../core/scripts/migrate_existing_repos.py --repo .` (`--scan <parent-dir>`, `--dry-run`).
