# Core Living-Repository Modes (Detailed Protocols)

`<skill-dir>` is the folder that holds the core skill's `SKILL.md`.

Detailed step-by-step protocols for `/lucid-lab:core` modes. Resolve `skills/` and `network/` paths relative to the Lucid Lab plugin root; keep `.living/`, `.mycelium/`, and manifest paths relative to the user's repository.

## Mode: `living-init`

**Trigger**: "set up living repo", "initialize living repo", "set up mycelium", "restructure this repo"

**Purpose**: Scaffold a new or existing repo into a `.living/`-enabled living repository.

**Antigravity IDE, App or CLI**: Use the short, executable sequence in `skills/core/references/antigravity-init.md` for an authorized initial scaffold. For an existing repo, audit first, propose the plan, and get user confirmation before running.

**Ask first**: the scaffold writes hooks into `.claude/settings.local.json`. Say so and wait for a yes, for a new repository too.

**Steps**:
1. Check if repo already has `.living/` directory.
2. **New repo**: Run full scaffold using `skills/core/scripts/init_repo.py`.
3. **Existing repo**: Run in restructure mode — audit current structure, propose migration plan, ask user to confirm before proceeding.
4. **Auto-install core convention packs**: Scan `network/conventions/*/CONVENTION_PACK.yaml` for packs with `core: true` and install each using `skills/core/scripts/install_convention.py` (`robust-analysis`, `report-generator`, `idea-generator`).
4a. **Scientific linters (ask, recommend yes)**: `scilintr` (Python/CRAN) and `scitexlintr`. Record answer with `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/setup_linters.py enable` or `disable` (writes `.living/linters.json`). Check versions with `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/check_linter_versions.py scilintr "scitexlintr>=0.2"`.
4b. **Workflow tool (ask)**: Snakemake, DVC, or neither. Run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/setup_workflow.py status` (exit 0 = already chosen; exit 2 = choose via `choose snakemake|dvc|none`, writing `.living/workflow.json`). See `skills/core/references/workflow-guide.md`.
4c. **Claim ledger (ask in plain text, strongly recommend yes)**: If `.living/claims.json` does not exist, strongly recommend initializing it with `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/claim_ledger.py init --repo <project-root>` (see `skills/core/references/claim-ledger.md`). Log opt-out in `.living/decisions.md` if declined.
5. **Set up skillpacks directory**: Create `skillpacks/` with `.gitignore` and `README.md` for external reference repos (`scientific-agent-skills`, `bioSkills`, `Autonomous-Science`).
6. Ask which **domain** conventions to install from `network/conventions/` (`bioinformatics`, `image-analysis`, `skill-bridge`, `manuscript-reproducibility`).
7. Generate canonical `MYCELIUM.md` guidance plus `CLAUDE.md` and `AGENTS.md` adapters using `skills/core/scripts/init_repo.py`.
8. Generate `ENVIRONMENTS_INSTALLATIONS.md` and top-level manifests (`ANALYSIS_MANIFEST.md`, `DATA_MANIFEST.md`, `ALGORITHM_MANIFEST.md`, `REFERENCE_MANIFEST.md`).
9. Initialize `.living/` (`decisions.md`, `learnings.md`, `conventions.md`, `log/LOG_REGISTRY.md`, `outputs/knowledge-transfers/`).
10. **Bootstrap knowledge system**: If `~/.mycelium/knowledge/` does not exist, run `skills/core/scripts/init_knowledge.py`, then `skills/core/scripts/generate_index.py --summary-heuristic`.
11. Create `todo/` with `TODO_REGISTRY.md` and `TODO_ITEM_TEMPLATE.md` (from `skills/core/templates/TODO_ITEM_TEMPLATE.md`).
12. Run `skills/core/scripts/validate_structure.py` to confirm everything is valid.
13. **Codex only**: After any plugin install or upgrade, remind the user to review and trust the bundled plugin hooks in Codex desktop app (Settings -> Hooks) and restart Codex.

**References**: `skills/core/references/folder-structure.md`, `skills/core/references/environment-setup.md`.

---

## Mode: `ingest`

1. Consult `skills/core/references/data-ingest-conventions.md`.
2. Determine data type, source, and format; check active domain conventions.
3. Place raw data in `data/raw/[dataset-name]/`.
4. Generate metadata in `data/metadata/[dataset-name]/` using `skills/core/templates/{schema.yaml,provenance.md,summary_stats.md}`.
5. Update `data/DATA_MANIFEST.md` using `skills/core/templates/dataset-manifest-entry.yaml`.
6. Log data cleaning/exclusion choices to `.living/decisions.md` and run the post-action protocol.

---

## Mode: `install-convention`

1. Consult `skills/core/references/marketplace-guide.md`.
2. List packs in `network/conventions/` (distinguishing `core: true` vs domain packs).
3. Run `skills/core/scripts/install_convention.py` to copy into `.living/conventions/[name]/`, register in `.living/conventions/ACTIVE_CONVENTIONS.yaml` (never hand-edit), and update `MYCELIUM.md`.

---

## Mode: `crystallize`

1. Consult `skills/core/references/skill-generation-guide.md` and `skills/core/templates/learning-entry.md`.
2. Read `.living/learnings.md` and `.living/decisions.md`; run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/detect_recurrence.py --living-dir <path>` to surface clusters (3+ related entries).
3. Promote transferable patterns to `~/.mycelium/knowledge/{domain}.md` (`status: unreviewed`).
4. Draft project-specific conventions in `.living/generated-conventions/[name]/` using `skills/core/templates/generated-convention.md` plus `ORIGIN.md`.

---

## Mode: `crystallize-findings`

1. Read recent `.living/log/` session log and analysis outputs; extract empirical scientific findings (not tooling insights).
2. **Claim-ledger gate**: If `.living/claims.json` exists, run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/claim_ledger.py gate-crystallize <claim_ids>`. Never crystallize `open` or `retracted` claims; carry `required_caveats` for `contingent` claims; label `conjecture` findings exploratory.
3. Match against `{meta-project}/.living/findings/INDEX.md` or create `{project}/.living/findings/{topic-slug}.md` (broad scientific question slugs) using `skills/core/templates/findings-entry.md` or `findings-topic.md`.
4. Upsert `.living/findings/FINDINGS_REGISTRY.md` using `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/upsert_table_row.py .living/findings/FINDINGS_REGISTRY.md F-NNN '| F-NNN | ... |'`.
5. Run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/crystallize_findings.py` to rebuild `INDEX.md` and registry tables.

---

## Mode: `transfer`

> Dormant unless nested in or acting as a meta-project with >=2 `.living/` sibling projects.

Follow `../transfer/SKILL.md` (designed for a background subagent). Propose each transfer first and write only what the user confirms. Confirmed transfers go to target `.living/learnings.md` with `source: {project} (auto-transferred)` and audit reports to `{meta-project}/.living/outputs/knowledge-transfers/YYYY-MM-DD.md`. Derive `mitigation_type` by the rule in `skills/core/templates/learning-entry.md`: `structural` if a shipped test, assertion, type constraint, frozenset, or schema validation enforces it; otherwise `convention` if a `.living/conventions.md` entry covers it; otherwise `ambient-awareness`.

---

## Mode: `contribute`

> Dormant manual workflow for packaging `.living/generated-conventions/[name]/`.

1. Read `.living/generated-conventions/[name]/` and `ORIGIN.md`.
2. Generalize repo-specific paths/names into placeholders (see `skills/core/references/skill-generation-guide.md`).
3. Expand into `.living/generated-conventions/[name]/pack/` in the user's repository (never the installed plugin folder) (`CONVENTION_PACK.yaml` from `skills/core/templates/convention-pack.yaml`, `analysis-conventions.md`, `qc-checklist.md`).

---

## Mode: `recall`

Filter `.living/learnings.md` and `.living/decisions.md` without whole-file reads:
`<skill-dir>/../../hooks/llpy <skill-dir>/scripts/recall_lessons.py --living-dir .living/ [--tag <tag>] [--term '<text>'] [--follow] [--id L-42|D-7] [--since YYYY-MM-DD] [--max 0] [--count-only]`
Check `.living/INDEX.md` (`By tag`) for candidate IDs first.

---

## Mode: `decision-status`

Read-only. Follow sections 1 and 2 of `skills/core/references/decision-status.md`: retrieve entries on the decision point, then resolve by explicit `**Supersedes**:`, scope match and compatible entries. To record a resolution, ask the user to type `/lucid-lab:decision-status <topic>`. This mode appends nothing.

---

## Mode: `migrate`

Use `/lucid-lab:init` (`<skill-dir>/../../hooks/ll migrate --dry-run`, then `<skill-dir>/../../hooks/ll migrate --repo .`) to upgrade legacy `mycelium` / `mycelium-extra` repos to `lucid-lab`. For `.living/`-only migration, run `<skill-dir>/../../hooks/llpy <skill-dir>/scripts/migrate_existing_repos.py --repo .` (`--scan <parent-dir>`, `--dry-run`).

---

## Mode: `todo-idea`

Follow the capture step of `../../ideas/SKILL.md`. It reserves the file name and keys the registry row on the file, so equal titles stay separate.

---

## Mode: `knowledge-init`

1. Run `skills/core/scripts/init_knowledge.py` to populate `~/.mycelium/knowledge/` idempotently.
2. Run `skills/core/scripts/generate_index.py` on projects with `.living/`.
3. Verify `~/.mycelium/knowledge/.last-audit` and `Global Knowledge Domains` tables in `~/.claude/projects/*/memory/MEMORY.md` (`skills/core/templates/knowledge/domain-table.md`).
