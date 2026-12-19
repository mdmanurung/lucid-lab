# Third-party notices

Lucid Lab is MIT-licensed (see [LICENSE](LICENSE)). It adapts material from the projects below. Each notice is kept as its owner wrote it.

## Matt Pocock's skills

Eight skills here adapt skills by Matt Pocock (MIT License, Copyright (c) 2026 Matt Pocock). They are the ones [Mycelium integration](docs/mycelium-integration.md) lists. Most parts carry an "Adapted from" line in their `SKILL.md`, reference file or template. The parts from `ask-matt`, `grill-with-docs`, `improve-codebase-architecture`, `to-questionnaire`, `wayfinder` and `writing-for-agents` have none.

| Skill here | Adapted from |
|---|---|
| `check-first` | `tdd`, `prototype` |
| `decision-status` | `grill-with-docs`, `domain-modeling`, `grilling`, `research` |
| `diagnose-result` | `diagnosing-bugs`, `improve-codebase-architecture`, `codebase-design` |
| `grill` | `wayfinder`, `chief-of-staff`, `to-questionnaire` |
| `handoff` | `handoff`, `claude-handoff` |
| `harden` | `writing-for-agents` |
| `init` | `wizard` (the template `skills/init/templates/template.sh` too) |
| `where` | `wait-what`, `ask-matt` |

The notice that comes with those skills:

```
MIT License

Copyright (c) 2026 Matt Pocock

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Mycelium

The `.living/` memory layer, convention packs (`network/conventions/`), Codex hook dispatcher (`hooks/mycelium-codex-dispatch.sh`), and skills `core`, `analyze`, `review`, `ingest`, `transfer`, and `codex-review` absorb and adapt [Mycelium](https://github.com/arjunrajlaboratory/mycelium) 0.11.0 by the Mycelium Contributors (Arjun Raj Laboratory), from commit `53772de118c8df9c79dd6bc282efd7eb9fec13b4` (harden is merged into `skills/harden`, `develop` and `lifecycle-audit` were retired, and `init`/`migrate` update legacy hooks).

The analysis template that `new-analysis` copies in a repository without a Mycelium setup comes from Mycelium 0.7.2. Its notice is in [skills/new-analysis/templates/MYCELIUM_LICENSE](skills/new-analysis/templates/MYCELIUM_LICENSE).

The notice that comes with Mycelium:

```
MIT License

Copyright (c) 2024 Mycelium Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Other sources

The triage mode of `ideas` adapts a rubric from Fischbach and Walsh, "Problem choice and decision trees in science and engineering", *Cell* (2024), through the Scientific Problem Selection skill of `anthropics/knowledge-work-plugins`. See the "Adapted from" line in `skills/ideas/references/triage-rubric.md` for the licence of that skill.
