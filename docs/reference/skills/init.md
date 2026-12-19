# init

Turns the approval gate on in a repository (`--preset standard|strict|minimal`), lays out new analysis or Python repositories (`repo` mode), generates interactive cluster setup bash wizards (`wizard` mode), or upgrades legacy `mycelium` / `mycelium-extra` repositories (`hooks/ll migrate`). Guide: [Approve and run](../../guides/approve-and-run.md).

## Synopsis

You type this skill; the agent does not start it on its own (`disable-model-invocation: true`, and Codex's `allow_implicit_invocation: false`).

```bash
hooks/ll init [--root DIR] [--preset standard|strict|minimal] [--paths GLOB ...] [--commands CMD ...] [--hours N] [--dry-run]
hooks/ll init --tools [--scilintr PATH] [--rscript PATH]
hooks/ll init --diagnose [--root DIR] [--plugin-root DIR]
hooks/ll migrate [--repo DIR | --scan PARENT_DIR] [--dry-run]
```

Invoke with `/lucid-lab:init` (Claude Code, OpenCode) or `$lucid-lab:init` (Codex). Run the script from stdin, never by path.

## Options

| Option | Meaning |
|---|---|
| `--root DIR` | Repository to gate. Default: the git top level of the current folder. |
| `--paths GLOB ...` | Value of `gated_paths`. Default `analysis/** nbs/**`. |
| `--commands CMD ...` | Value of `gated_commands`. Default `sbatch snakemake nextflow`. |
| `--hours N` | Value of `approval_hours`. Default 24. Must be finite and 0 or more; 0 expires every approval. |
| `--dry-run` | Report what would change; write nothing. |
| `--tools` | Also record where `scilintr` and an `Rscript` whose R has scilintr are, in `tools.json`. Looks at `--scilintr` / `$LL_SCILINTR`, `--rscript` / `$LL_RSCRIPT`, then `PATH`, and checks that each works. |
| `--scilintr PATH`, `--rscript PATH` | With `--tools`: the tool's path. |
| `--diagnose` | Read-only report. Cannot be combined with an option that writes. |
| `--plugin-root DIR` | With `--diagnose` only: this plugin's folder. Default: `$CLAUDE_PLUGIN_ROOT`, `$PLUGIN_ROOT`, or beside the script. |

## Reads

The repository's top-level folders (to warn when the default gated paths do not exist); `.gitignore`; `.mycelium/plugin-root` for the Mycelium version. `--diagnose` also reads `gate.json`, `hooks/hooks.json`, `hooks/codex.json`, `tools.json`, the newest line of `receipts.jsonl` and of `gate-errors.jsonl`, and checks which of h5py, scilintr, Rscript and sacct are present (presence only; nothing is run).

## Writes

| What | Where | When |
|---|---|---|
| `gate.json` | `.lucid-lab/gate.json` | once; `{}` when you pass no options |
| ignore line | `.gitignore` gains `.lucid-lab/`, `.lucid-lab-artifacts/`, `**/provenance/.publish.lock` and `**/provenance/.transactions/` | when not already ignored |
| `tools.json` | `.lucid-lab/tools.json` | with `--tools` |

`--diagnose` and `--dry-run` write nothing. The script never commits. When a gate is already on (here or in a parent folder), the script prints `already gated`, the effective config and a note that nothing changed, and exits 0 (1 if that `gate.json` is unreadable); with `--tools` it still records the tools.

## Defaults and switching off

Not on until invoked. Type `gate off` to switch the gate off without deleting anything, and `gate on` to switch it back on ([gate](../gate.md#typed-commands)). Deleting `.lucid-lab/gate.json` also turns the gate off for that repository. Its records stay in `.lucid-lab/`; `verify` then reports the runs of a plan as unrecorded, which is a gap and never a clean pass.

## What `--diagnose` reports

Effective config (defaults merged with `gate.json`, invalid values flagged, unknown keys named; `loops` takes `off`, `warn` or `block`), the events registered in `hooks/hooks.json`, `hooks/codex.json` and `hooks.json` (the OpenCode adapter is not checked), whether an existing `.mycelium/plugin-root` came from a tested Mycelium release (`0.9.3`, `0.11.0`), tool presence, the newest receipt's host and exit status, and the last gate error. Its closing note applies: a registration or a `gate.json` does not prove your host has enabled or trusted the hooks. Check `/hooks` in Codex or Claude Code and restart the session.

## Confirmation

| Step | Kind |
|---|---|
| Never overwrite an existing `gate.json` | Enforced by the script |
| Asking which folders to gate when the defaults do not exist | The agent's instruction |
| Never installing packages without asking (`--tools`) | The agent's instruction |

## Notes

- A gate found in a parent folder applies to a nested repository too.
- After `init`, the gate is live on the next tool call in any session that loaded and enabled the plugin's hooks at start. A session started before installation needs a restart. OpenCode needs the `opencode/` plugin directory in `plugins` ([Installation](../../installation.md)).
- Every key is explained in [gate.json](../gate-json.md).
- For R or Python package scaffolding (`init repo`), follow [Develop a package](../../guides/develop-a-package.md) first to prove the gap and rule out upstream contribution.
