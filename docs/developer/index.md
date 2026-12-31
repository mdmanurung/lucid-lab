# Developer documentation

Contributions are welcome. Lucid Lab sits between a plan and its execution, so small changes to
command recognition, hook payloads, or schema markers can alter what runs or how evidence is
graded. Every contribution starts with the intended behavior and the regression checks that prove
it across Claude Code, Codex, OpenCode, and Antigravity.

Ways to contribute:

- **Report bugs or edge cases** on [GitHub Issues](https://github.com/mdmanurung/lucid-lab/issues)
  with the host, command, and gate/verify output.
- **Add guard tests and ablations** (`tests/e2e/ablate.py` and `hooks/tests/`) so every new guard
  has a red fixture and a benign control.
- **Improve guides and examples** — the website and repository share the same Markdown sources,
  validated by `tests/test_sphinx_site.py` and `sphinx -W`.
- **Qualify host adapters** across Claude Code, Codex, OpenCode V2, and Antigravity CLI.

::::{grid} 1 2 3 3
:gutter: 2

:::{grid-item-card} Development & testing {octicon}`tools;1em;`
:link: /docs/development
:link-type: doc

Run unit, e2e, ablation, living-layer, and OpenCode suites, regenerate the `gate-diff` oracle, and
build the Sphinx site locally.
:::

:::{grid-item-card} Design decisions {octicon}`milestone;1em;`
:link: /docs/decisions
:link-type: doc

Read the architectural decision log (`UD-*`), worktree policy for `hooks/`, and 1.x surface
stability rules.
:::

:::{grid-item-card} Package development guide {octicon}`package;1em;`
:link: /docs/guides/develop-a-package
:link-type: doc

Follow the five-stage workflow and four verification levels for developing scientific R and Python
packages with Lucid Lab.
:::
::::

```{toctree}
:maxdepth: 2
:hidden:

../development
../decisions
```
