# codex-review

Addresses `@codex` review comments on a pull request by generalizing each comment into an error pattern, sweeping the whole branch once, adding tests, and posting a confirmed reply. Absorbed and adapted from [Mycelium](https://github.com/arjunrajlaboratory/mycelium) (0.11.0, MIT).

## Synopsis

Invoke with `/lucid-lab:codex-review [PR-number-or-url]` (Claude Code, OpenCode, Antigravity) or `$lucid-lab:codex-review [PR-number-or-url]` (Codex).

## Workflow

1. Resolves the PR via `gh pr view` and fetches open inline, review-summary, and issue comments authored by Codex (case-insensitively matching `codex` in the login, never `.user.type == "Bot"` alone).
2. Generalizes each finding into a codebase-wide error pattern and sweeps the branch so recurring instances are fixed in one round.
3. Adds or updates regression tests and runs the relevant test suite.
4. Drafts the PR reply and posts only after you confirm.

## Reads

GitHub PR metadata and review comments via `gh`, branch diff, and affected source/test files.

## Writes

| What | Where | When |
|---|---|---|
| Pattern fixes and regression tests | Affected branch files | During remediation |
| PR comment reply | GitHub PR via `gh` | Only after you confirm |

## Confirmation

| Step | Kind |
|---|---|
| Confirming candidate bot author if no login clearly matches `codex` | The agent's instruction |
| Confirming before posting replies to the PR | The agent's instruction |

## Notes

- Use [review](review.md) for general scientific, statistical, or analytical code review outside Codex PR feedback.
- Regression tests added during remediation should align with [scientific-rigor.md](https://github.com/mdmanurung/lucid-lab/blob/main/skills/core/references/scientific-rigor.md) and the 4-Layer Validation Recipe (`L1`–`L4`, [Validation recipes](../../validation-recipes.md)).
