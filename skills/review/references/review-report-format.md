# Review Report Format & Grill Protocol Reference

Detailed output format and grill-mode rules for `/lucid-lab:review`.

## Report Output Path
Write the synthesized review to `.living/outputs/reviews/YYYY-MM-DD-<scope-slug>.md` (e.g., `2026-04-24-pr-127.md`, `2026-04-24-working-tree.md`, `2026-04-24-melanoma-focus-c7-c8.md`).

## Report Template

```markdown
# Review — <scope> — YYYY-MM-DD

**Scope**: <PR / commit range / working tree / pasted diff / analysis directory>
  (scoped review: add `; focus: C7, C8; cleared: C1–C6`)
**Files reviewed**: N
**Sub-agents run**: 7 specialists in <n> sub-agents (lighter tier: <names>,
  or "all on the primary model"; list any skipped and why)

## Key decisions in this analysis

- **<Decision>** — <one-line description>. <see F2 if linked, or no
  link if informational>

## Questions for the analyst

Three to five open-ended questions whose answers would change which
findings matter most (analysis goal, replicate type, downstream use,
acceptable false-positive rate, registration status, deployment context).

- <Question>

## Findings

### Empirical claims & results
#### Major
##### F1. <short description>
`<results doc>:<line>`; table `<outputs/tables/file.csv>`
```text
<1-5 lines of results prose, verbatim>
<contradicting table rows, or a compact recomputation result>
```
**Why it matters here**: ... (say whether the conclusion's core verdict holds)
**Fix**: ...

### Statistics & causal inference
#### Major
##### F2. <short description>
`<file>:<line>`
```python
<1-5 lines verbatim>
```
**Why it matters here**: ...
**Fix**: ...

#### Minor
##### F3. ...

### Data pipeline & leakage
... (Major / Minor under each category)

### Bioinformatics
...

### LLM coding antipatterns
...

### Documentation & schema fidelity
...

### Code quality
...

## What was checked but is fine
- **Empirical claims & results**: <one sentence, or the self-skip line>
- **Statistics & causal inference**: <one sentence>
- **Data pipeline & leakage**: <one sentence>
- **Bioinformatics**: <one sentence, or "no biology here">
- **LLM coding antipatterns**: <one sentence>
- **Documentation & schema fidelity**: <one sentence>
- **Code quality**: <one sentence>

## Finding tally

| Category | Major | Minor | Total |
| --- | ---: | ---: | ---: |
| Empirical claims & results | N | N | N |
| Statistics & causal inference | N | N | N |
| Data pipeline & leakage | N | N | N |
| Bioinformatics | N | N | N |
| LLM coding antipatterns | N | N | N |
| Documentation & schema fidelity | N | N | N |
| Code quality | N | N | N |
| **Total** | **N** | **N** | **N** |

## Notes
- Cross-cutting observations: compound findings sharing one remediation path, "did this code ever run" questions, etc.
```

## Grill Mode Protocol
Triggered by `/lucid-lab:review grill` or "grill me on this analysis". Read `skills/core/references/review/grill-mode.md` and follow it:
1. Identify consequential decisions in `.living/decisions.md` and analysis scripts (statistical test, multiple-comparison handling, filtering thresholds, normalization, clustering, train/test split, estimand, reference).
2. Ask **one question per turn**, conversationally (never dump a numbered checklist).
3. After ~5–8 exchanges (or when the user says stop), summarize which choices have clear justifications, which are uncertain, and offer `todo/` follow-ups.
4. Probe weak justifications gently with follow-up questions rather than lecturing.
