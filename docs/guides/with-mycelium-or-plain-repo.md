# Living repositories (`.living/`) and plain repositories

Lucid Lab works in both a **living repository** (initialized with `/lucid-lab:core living-init`, which creates `.living/`) and a **plain git repository**. With `.living/`, Lucid Lab reads the project's decisions, findings, and conventions first; without `.living/`, it starts from your README, docs, tests, config, and code.

![A living repository (.living/) provides project decisions, findings and memory. A plain repository provides its README, documentation, configuration and code. Both use explicit approvals in Lucid Lab.](../figures/repository-context.svg)

Both routes use the same explicit approval method. The `.living/` memory layer and living-repository skills remain optional; the table below shows which tasks use them.

## What you control here

- **Your typed word:** the same approvals in both cases. Neither planning nor review approves a run on your behalf.
- **Shown to you:** where the plan's evidence came from (`repo: <path>`), and what the install can see (`init --diagnose`).
- **To say no:** planning, data-contract checks, and `verify` never write `.living/` or manifests. `decision-status` appends a resolution, `harden` edits one learning, and `ideas` writes under `todo/` only when invoked. Turn the gate off with `gate off` or by removing `.lucid-lab/gate.json`.

## Steps

1. **Detect.** A repository has living memory when `.living/` exists. Partial structure is normal, and missing manifests, index, or findings are treated as normal.
2. **Check the install.** Read-only, writes nothing:

   ```text
   /lucid-lab:init --diagnose
   ```

   This reports the effective config, hook registrations, any `.mycelium/plugin-root` version note, and which optional tools are present. A registration does not prove the host trusts the hooks; check `/hooks` and restart.
3. **Plan.** In a living repository, `grill` reads `.living/` decisions, findings, and conventions first. In a plain repository, it reads the README, docs, tests, config, and code.
4. **Run.** Use `/lucid-lab:analyze` or your own workflow. The approval gate applies either way.
5. **Review before the freeze.** Use `/lucid-lab:review` or your own review tools. The gate does not check that a review happened.
6. **Record.** `verify write` saves provenance in the analysis folder. In a living repository, log the verification status and the plan's "Decisions to record" in `.living/decisions.md`.

| Task | Living repository (`.living/`) | Plain repository |
|---|---|---|
| Decisions and learnings | `.living/decisions.md`, `learnings.md` | `decision-status` and `harden` say so and stop |
| Plan sources | `.living/`, manifests, findings | README, docs, code |
| Data lineage | `verify` reads `.living/log/data-lineage/` for gaps | none, no message |
| Implement, review, report | `analyze`, `review`, `report` | your own tools (or `report` on scaffolded folders) |

## Worked example

Real output of `init --diagnose` from the harness fixture project, which has no `.mycelium/plugin-root` pointer:

```text
lucid-lab diagnose (read-only; nothing was written)
gate: on, from <project>/.lucid-lab/gate.json
hooks: plugin root not found (/); pass --plugin-root DIR, the folder holding hooks/.
mycelium: none found here (no .mycelium/plugin-root); lucid-lab works without it.
last observed:
  no run receipt recorded yet.
  no gate error recorded.
note: a hook registered in a manifest, or a gate.json in the repository, does not prove the host has enabled or trusted the hooks. Check /hooks in Codex or Claude Code, and restart the session.
```

The `hooks:` line appeared because the harness did not pass `--plugin-root`; do so if yours says the same.

## What this does not guarantee

Data-lineage extraction covers finished sessions only, and static lineage never proves which run produced an output. See [what this does not guarantee](../concepts/not-guaranteed.md).

## Reference

[init](../reference/skills/init.md) · [grill](../reference/skills/grill.md) · [Provenance and absorbed Mycelium architecture](../mycelium-integration.md) · [gate](../reference/gate.md)
