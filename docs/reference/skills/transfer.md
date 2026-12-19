# transfer

Scans `.living/learnings.md` across sibling projects in a meta-project and proposes actionable transfers, writing to another repository only after you confirm. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT).

## Synopsis

Invoke with `/lucid-lab:transfer` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:transfer` (Codex). Designed to run as a background subagent.

## Prerequisites

Runs only in a meta-project (or a project nested inside one) that contains **two or more** sibling repositories with `.living/`, one or two levels below the parent `.living/` folder. Otherwise it stops and says so.

## Reads

Each sibling project's `.living/INDEX.md` and the tail of `.living/learnings.md` (last 80 lines), plus the meta-project `.living/learnings.md` baseline (last 100 lines).

## Writes

| What | Where | When |
|---|---|---|
| Transfer proposal | Printed report | Always (read-only pass first) |
| Transferred learnings & audit trail | Target `<project>/.living/learnings.md`, `.living/outputs/knowledge-transfers/` | Only after you confirm each transfer |

## Confirmation

| Step | Kind |
|---|---|
| Proposing candidate transfers and waiting for confirmation before writing to sibling `.living/` files | The agent's instruction |

## Notes

- Session start offers a knowledge transfer only when the parent `.living/` folder actually has two or more sibling `.living/` projects one or two levels down.
- To promote a single-project learning into a structural test in the current repository, use [harden](harden.md).
