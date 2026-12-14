# Third-party notices

mycelium-extra is MIT-licensed (see [LICENSE](LICENSE)). It adapts material from the projects below. Each notice is kept as its owner wrote it.

## Matt Pocock's skills

Thirteen skills here adapt skills by Matt Pocock (MIT License, Copyright (c) 2026 Matt Pocock). Twelve carry an "Adapted from" line in their own `SKILL.md`, reference file or template; `handoff-resume` has none and is listed because [Mycelium integration](docs/mycelium-integration.md) names it as an adaptation. The thirteen are the ones that page lists.

| Skill here | Adapted from |
|---|---|
| `check-first` | `tdd` |
| `diagnose-result` | `diagnosing-bugs` |
| `improve-structure` | `improve-codebase-architecture`, `codebase-design` |
| `glossary` | `grill-with-docs`, `domain-modeling`, `grilling` |
| `prototype-analysis` | `prototype` |
| `research-note` | `research` |
| `analysis-map` | `wayfinder`, `chief-of-staff` |
| `setup-wizard` | `wizard` (the template `skills/setup-wizard/templates/template.sh` too) |
| `re-pitch` | `wait-what` |
| `skill-style` | `writing-for-agents` |
| `ask-extra` | `ask-matt` |
| `handoff` | `handoff`, `claude-handoff` |
| `handoff-resume` | `handoff`, `claude-handoff` (as the integration page lists it) |

`questionnaire` also says it adapts Matt Pocock's `to-questionnaire`. It is not one of the thirteen listed in the integration page, and it is named here so that its source is not left out.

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

The `mycelium/` folder is [Mycelium](https://github.com/arjunrajlaboratory/mycelium) 0.11.0 by the Mycelium Contributors (Arjun Raj Laboratory), at commit `53772de118c8df9c79dd6bc282efd7eb9fec13b4`, with its git history. It has been changed here: the skill namespace is `mycelium-extra:`, `harden` is merged into `skills/harden`, init replaces hooks left by the standalone plugin, and the logo, two figures and the root agent files are removed. `git log -- mycelium` lists every change.

The analysis template that `new-analysis` copies in a repository without a Mycelium setup comes from Mycelium 0.7.2. Its notice is in [skills/new-analysis/templates/MYCELIUM_LICENSE](skills/new-analysis/templates/MYCELIUM_LICENSE).

The notice that comes with `mycelium/`, also kept in [mycelium/LICENSE](mycelium/LICENSE):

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

`idea-triage` adapts a rubric from Fischbach and Walsh, "Problem choice and decision trees in science and engineering", *Cell* (2024), through the Scientific Problem Selection skill of `anthropics/knowledge-work-plugins`. See the "Adapted from" line in `skills/idea-triage/references/triage-rubric.md` for the licence of that skill.
