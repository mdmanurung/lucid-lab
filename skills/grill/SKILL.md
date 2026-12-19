---
name: grill
description: "Planning: turn a research, analysis, or software task into a sourced step-by-step plan and wait for approval (unless the gate is off). Use to scope, plan, pressure-test, or promote explore runs; not for reviewing finished code or results (use Mycelium's review)."
---

# Lucid Lab: Grill

Turn a proposed task into a sourced, step-by-step plan before anything runs. Ask for the user's question first, retrieve, decide what the evidence supports, ask the user only what remains, then stop and wait for approval. Make no edits during this skill. The one exception is `gate off`, where the plan runs without waiting (section 4).

## 0. Take the question from the user's words

Do not stop to ask for the question or the claim. Quote the question, or for a software task the goal, verbatim from the invocation, the handoff, the user's messages, or the Purpose of the target analysis doc (where new-analysis records the user's words tagged `[human-stated]`). For a scientific task, also quote the claim the user hopes to make when they stated it. When they did not, write `> Hoped-for claim: not stated (optional)` and add one line under the plan: type the claim to add it. Never draft a claim, a hoped-for result or example claims: a drafted answer anchors the user to it. A claim the user does not give blocks nothing and is not asked again.

## 1. Retrieve before asking

- Locate the project root and obey its instructions (`CLAUDE.md`, `AGENTS.md`, and similar).
- A repository uses Mycelium when `.living/` exists. `MYCELIUM.md` is optional: many Mycelium repositories carry only a Mycelium block in `CLAUDE.md` or `AGENTS.md`, or no guidance file at all. Partial structure is normal. Follow [references/mycelium.md](references/mycelium.md) for the lookup order, entry-ID caveats, and fallbacks.
- In another repository, use its instructions, README, docs, tests, config, and code. With no repository, use the user's supplied context and mark missing evidence.
- Read `GLOSSARY.md` at the root when it exists (with `GLOSSARY-MAP.md`, the glossary of the context the task touches) and use its terms in the plan.
- Finding facts is your job, never the user's: do not ask the user anything a file, a search or a read-only probe can answer. When a lookup is slow, run it in a read-only sub-agent where the host has one, and ask the questions that do not depend on it meanwhile; only the questions downstream of it wait.
- Search narrowly with `rg` and read excerpts; do not load whole memory histories or large data. Before stating that something is absent, run a targeted search for it.
- When the task revises an approved plan, read the `track-changes` review brief (what changed against the approved intent) instead of re-deriving the changes, and treat its Unknown lines as open. It sits at `.lucid-lab/track-changes/<analysis path with `/` written as `__`>/brief.md`: a folder name two analyses share gets a `-<hash>` suffix, and `track-changes` prints the folder it wrote. Check its second line, `Snapshot <time> · original plan <hash> · current plan <hash>`: use it only when `current plan` is the plan you are revising and the snapshot time is later than that plan's approval; otherwise it predates the plan, so run `track-changes` again before relying on it.
- When `contracts/<analysis>.yaml` exists in the analysis folder and lucid-coder is installed, read it through lucid-coder's CLI (find the plugin root with a read-only `ls` under `~/.claude/plugins/cache/lucid-coder/lucid-coder/`; the file is read-only to you). Run `node <lucid-coder root>/scripts/contract.js asks contracts/<analysis>.yaml`: it prints one dotted path per field still set to `ask`. Each path is a `user` question in section 3, worded in the user's terms, and never a `default`. Run `contract.js status contracts/<analysis>.yaml` and cite its line under Evidence (`approved`, `not approved` or `approval stale`) tagged `[agent-derived: contracts/<analysis>.yaml]`; a contract that is not approved or stale is an open item in the plan, not a settled fact. Hand the table check to [data-contract-check](../data-contract-check/SKILL.md) once the sample table is known. Name the contract file under `Inputs:` so the gate pins it. With no contract file, or without lucid-coder or `node`, skip all of this and change nothing else.
- When the plan runs an existing R or Python script (not one it will write), list its knobs read-only: `<skill-dir>/../../hooks/ll verify knobs <script> [<script> ...]`. They are the top-level all-caps values lucid-coder's house style keeps after the header. Each knob that could change a headline estimate, a ranking, a selected feature or a conclusion is its own plan row, sourced `inherited: <script>`, and the recommended answer is the script's value (flagged when it differs from the package default). Ask for a one-line confirm in the impactful-choices table. A path or root is not a knob. A script that keeps its values inline has no knob block: say so and read the code for the values.
- Check whether findings, outputs, or a prior analysis already answer the task. If they do, say so first, cite them, and make reuse versus re-run an explicit choice in the plan.
- Probe safely. Prefer file reads and `rg` (a file's header line often answers a column question). If a data property must be checked (columns, layers, dimensions, sample counts), use a brief inline read-only probe (`python3 -c`, `Rscript -e`, or heredoc stdin) that writes nothing, run with the interpreter or environment the repository documents (for example `conda run -n <env> python -c ...`). A probe's output is an observation: tag it `[agent-derived: probe of <file>]` and never turn it into the plan's or a contract's expected value, or the data checks itself. `lucid-coder.yaml` at the root names it (`env.manager`, `env.name`, `env.r`, `env.python`): use those paths, and keep one Evidence bullet `Environment: <manager> <name> [agent-derived: lucid-coder.yaml]`, or `Environment: not recorded [agent-asserted: none]` when no file names one. If the probe fails, do not debug it: mark the property unverified and make checking it the plan's first validation step. For sample-table properties the plan's validity rests on (cohort levels and counts, unit of replication, pairing, batch versus contrast), use the data-contract-check skill (process-substitution form only, so no file is written) instead of ad hoc probes; a blocking alert becomes a plan edit or a `DECISION_REQUIRED`. When the plan rests on a metadata table nobody has opened, you may also offer its optional descriptive profile (`data-contract-check --profile-only`): it describes, it is not a check, and no expectation may be taken from it. Never run a repository script, notebook, or pipeline by path during grilling: in a Mycelium repository that opens the post-action cycle, and the Stop hook then blocks until `.living/` is updated. If a Mycelium hook demands post-action updates anyway, tell the user which command tripped it and follow the hook.

## 2. Reconstruct and challenge

For analysis work, read [../check-first/SKILL.md](../check-first/SKILL.md) (plot-first evidence). Make plots the primary interpretive outputs. Carry each question's figure path, source data, and visual check into the existing plan; use tables only with a stated fallback reason. This remains read-only and adds no interview questions. For each headline estimate, the Validation cell also names two things beyond its check: an external arbiter, what other than the agent or the user would show the result right (a held-out cohort, a positive control, an orthogonal assay), and the result that would change the decision, with the noise floor. Naming them is the user's call when they are impactful, so they follow the impactful-choices rule: asked, never a `default`. The "Explain the number" section of [../check-first/SKILL.md](../check-first/SKILL.md) says what the report must then show.

For scientific and statistical work, use [references/scientific-conventions.md](references/scientific-conventions.md) **after** obtaining the user's question and retrieving project evidence. Identify only *activated* domain guidance, selectively read its relevant sections, and carry consequential scientific rules, exceptions, sources, and falsifiable checks into the existing plan. Never mistake a convention for proof that a dataset or implementation satisfies it. This adds no interview questions, approval authority, execution, or external retrieval.

Keep a compact internal evidence map: claim, source/path, date or commit if material, status (`intended`, `implemented`, `observed`, `proposed`), applicability, and confidence. Distinguish current user intent from repository evidence and from your inference. A file's existence does not prove its outputs are current; a past decision does not prove the current implementation follows it.

Test only relevant axes: goal, evidence/data, assumptions, meaningful alternatives, failure modes, and validation. When the plan is blocked — a decision point that will not resolve from the repository, or a claim whose discriminating check cannot yet be written — work it with [references/polya-heuristics.md](references/polya-heuristics.md), which backward-chains claim to estimand to replication unit to check and applies five selective heuristics; it adds plan rows, never questions. For scientific work, distinguish exploration, prediction, and causal or mechanistic inference, and identify the unit of analysis and obvious leakage or confounding risks. For any bioinformatics or statistical analysis, walk [references/analysis-decisions.md](references/analysis-decisions.md): every applicable decision point must appear in the plan with a source, and none may stay implicit. Then walk [references/llm-failure-modes.md](references/llm-failure-modes.md): for every applicable failure mode, the plan names a guard with a source, and never claims a `planned:` check already runs. The lists set coverage, not reading depth. A standing repository contract (for example scientific rules in `AGENTS.md` or an active convention) is valid `repo` evidence, and a point that cannot be sourced cheaply becomes a labeled default with a validation step.

Challenge vocabulary as you go. When the user's word conflicts with `GLOSSARY.md`, or is overloaded (sample: donor, library or cell? replicate: biological or technical? batch, contrast, layer), name the conflict and propose one term. A term the plan settles goes in the brief's Terms to record.

When the task creates, wraps, or changes a package or reusable bioinformatics tool (a `DESCRIPTION`, a `pyproject.toml` or `setup.cfg` with a package folder, or turning scripts into a package), follow [references/package-plans.md](references/package-plans.md) and [../iterate/references/package-lifecycle.md](../iterate/references/package-lifecycle.md): prove the gap and minimum testable claim first, and name each row's seam and the test that fails first with an expected value from an independent source.

Challenge a premise directly when the repository contradicts it. When a prior decision or finding rejects the design the user asked for, do not silently override either side: present the evidence, recommend the repository's position or a reconciled design, and ask if the user owns the trade-off. Do not manufacture objections or expand the scope into an exhaustive audit.

Resolve apparent conflicts by checking authority, recency, **applicability**, and whether a source explicitly supersedes another. Implementation describes what ran; conventions and decisions may describe what should run. When two or more decision entries cover a choice the plan depends on, settle them with the parser and resolution rules in [decision-status](../decision-status/SKILL.md) (read the file; the agent cannot invoke that skill), but write nothing: a resolution the user confirms goes in the brief's "Decisions to record". To settle conflicting decision entries, point the user to `/lucid-lab:decision-status`.

## 3. Source every decision; gate every question

Resolve each consequential decision by the first rule that applies:

1. Repository or other available evidence settles it: cite it (`repo: <path>`). A choice an earlier stage already made (its code, config or analysis doc) is never silently reused: it gets its own plan row, sourced `inherited: <path>`, which is not settled until the user confirms it in one line. A closed decision recorded in the repository (a decision entry or an `AGENTS.md` contract) counts as `repo:`, not `inherited:`.
2. A defensible technical choice exists within the project's constraints, and it does not settle something the user owns (the scientific question, the estimand, or an accepted trade-off): choose it and label it (`default: <reason>`). Never for an impactful choice (see below).
3. Plausible answers would change the scientific question, data, method, interpretation, deliverable, or next action, and the user owns the choice: ask (`user`). When such a methodological question has no repository evidence, the question may add an evidence lookup as one option; follow [references/evidence-assistance.md](references/evidence-assistance.md). When the user asks for Socratic mode, or types `explain row N`, `explain plan` or `challenge row N`, follow [references/socratic.md](references/socratic.md); all are read-only and off by default.
4. Otherwise drop it, or park it with a return condition (`answer from <role>` triggers questionnaire mode below).

**Impactful choices.** A choice is impactful when a plausible alternative would change a headline estimate, ranking, selected feature, or conclusion (preprocessing, filters, feature/sample selection, model family/priors, covariates, random effects, hyperparameters, thresholds, multiple-testing family, endpoint/time anchor, seeds/replicates). An impactful choice is always `user`, `inherited:`, or closed `repo:`, never `default`. Put every impactful choice of a round in one confirmation table. **package-defaults-first:** recommend the package default, stated as package, version and default value; list an alternative only with a named paper/theory, repo/corpus count, or yardstick (no yardstick = drop tuning grid). A package with no default or a seed gets no invented default (`A seed has no package default: ask`). The user's own answer is always accepted and becomes Source `user`. For `inherited:` or closed `repo:`, recommend that value, flagged if it differs from the package default. During a run, an unplanned impactful choice stops the run for a question.

Ask in **rounds** (`Q1`, `Q2`, ... with `Evidence`, `Options`, `Recommended:`). Any question whose answer depends on another still open waits for the next round. Recompute the frontier after answers; stop when no user-owned unknown would change the plan. Cap: **five questions per grill**, counted across rounds, not per round (circuit breaker; never applies to impactful choices). At the cap, turn remaining user-owned points into labeled defaults. If the user says "one question at a time," ask one per message. When a round holds an open impactful-choice row, offer `grill visual` in one line.

```
**Q1. <title>**
Evidence: <what the repository says, with paths>
Options: (a) ... (b) ...
Recommended: (a), because <reason>
```

## 4. Converge, brief, and wait

After each answer, check: **would plausible answers to any remaining user-owned unknown change the plan?** Before writing the brief, walk every consequential branch of the decision tree (`repo`, `user`, `default`, or parked) and report `Frontier:`. End with `Plan status:`:

- `READY`: every consequential decision is sourced from the repository or the user.
- `READY_WITH_ASSUMPTIONS`: the plan is stable, resting on labeled, reversible defaults.
- `DECISION_REQUIRED`: a user-owned choice leads to materially different plans (estimand, data, or deliverable) and no default is defensible.

Write a brief of at most 150 words (the plan table, quoted question, `Inputs:`, `Outputs:`, `Facts:`, `Frontier:`, `Plan status:`, `<!-- plan-evidence -->`, and [references/llm-failure-modes.md](references/llm-failure-modes.md) guards do not count). Open with section 0 verbatim:

```
> Question (user's words): "<answer>"
> Hoped-for claim: "<answer>"
```

(Software tasks omit the claim line; if none was stated, write `> Question: not stated.`.) Then these sections in order per [references/brief-format.md](references/brief-format.md):

- **Objective**: the question and, for scientific work, the estimand or contrast.
- **Evidence**: one bullet per fact ending in `[human-stated]`, `[agent-derived: <artifact path>]`, or `[agent-asserted: <source>]` (`[agent-asserted: none]` with no source), then `Facts: <counts>.` Include any bullet naming a failure, flag, or unverified fact.
- **Inputs**: `Inputs: <path>, <path>` (or `Inputs: none`); run plans also list frozen code per [references/run-plans.md](references/run-plans.md).
- **Outputs**: `Outputs: <path>, <path>` (or `Outputs: none`); mark `outputs/<script stem>/` `(overwrite)`; existing paths need a fresh run folder or `(overwrite)`.
- **Plan**: one numbered table (`Step`, `Choice`, `Source`, `Validation`). `Step` names every script/notebook/pipeline/launcher by repo path (the gate grants runs from this column alone). Mark finished steps `(done)`.
- **Run blocks (optional)**: `<!-- exact-execution {...} -->` and `<!-- validation-bindings {...} -->` per [references/run-plans.md](references/run-plans.md).
- **Plan evidence (optional)**: JSON in a comment, never a table: `<!-- plan-evidence {...} -->` per [references/plan-evidence.md](references/plan-evidence.md) when >=2 Evidence bullets rest on a file read.
- **Assumptions and risk**, **Parked**, **Frontier**, **Decisions to record** (`.living/decisions.md` or ADR; per-run [references/decision-log.md](references/decision-log.md)), **Terms to record**, **Next action**.

End your final message with `Plan status: READY`, `Plan status: READY_WITH_ASSUMPTIONS`, or `Plan status: DECISION_REQUIRED` on its own line. Offer `/lucid-lab:plan-review` once when scientific. Never print or guess an approval hash or add `LUCID_LAB_EXPLORE=1` unrequested. With the gate on, stop and wait even under an active `/goal` for `approve`; if `.lucid-lab/off.json` exists, start executing.

## Modes: visual, map, questionnaire, resume, explore

- **Visual (`grill visual`)**: write the questions JSON to `.lucid-lab-artifacts/grill-<slug>.json` per [references/questions-schema.md](references/questions-schema.md), build the self-contained HTML deck with `scripts/build_deck.py` to `.lucid-lab-artifacts/grill-<slug>.html` (using `templates/deck.html` and `references/example-questions.json`), and let the user inspect options/figures in browser before answering in chat. The page grants and approves nothing.
- **Analysis map (`grill map`)**: track strategic multi-step plans in `MAP.md` and stage tickets (`templates/MAP.md`, `templates/ticket.md`, [references/destinations.md](references/destinations.md), [references/strategic.md](references/strategic.md)) using `scripts/map_status.py`.
- **Questionnaire (`grill questionnaire`)**: turn parked `answer from <role>` questions into a structured Markdown/text questionnaire to send to a collaborator, core, or PI; log returned answers back as `human-stated`.
- **Resume / debug / freeze**: restate section 0, ask only unresolved consequential choices. After two fixes with one premise fail the same check, stop, state the premise, propose one read-only test, and ask one question. Use `allow explore <plan hash>` for bounded debugging; revise and re-freeze run plans with fresh `Outputs:` for reportable runs.
- **Promote explore runs**: run `<skill-dir>/../../hooks/ll verify explore [--session ID | --all]` read-only to list explore runs, then grill as usual with fresh `Outputs:` paths.
