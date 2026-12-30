# Schema registry

This page records two marker conventions for the records the tool writes, and lists the `lucid-lab.<name>.v<N>` schema names that the code in `hooks/`, `skills/` and `opencode/` uses today, with who writes and reads each one.

1. **A string `schema`**: `schema: "lucid-lab.<name>.v<N>"`. This is the form in the first table. The eval files use `mx-eval-<kind>/<n>` in the same field.
2. **An integer `schema_version`** (UD-63, 2026-12-01). From 1.0.0-rc.1, frozen JSON records that had no marker carry `schema_version: 1`. The list is below. A reader accepts a record that lacks it.

Which files stay readable in 1.x is set by the 1.x column of [State files](state-files.md) (UD-62), not by this page. The name table below has no 1.x column: whether the contract results, data contracts, profiles and the journal are 1.x promises is not decided. See [Compatibility](compatibility.md).

The list is checked by `tests/test_schema_registry.py`. The test scans every file under `hooks/`, `skills/` and `opencode/` except folders named `tests`, finds each name that matches `lucid-lab.<name>.v<N>`, and fails when a name has no row here or a row has no name in the code. It also fails when a path in the "Written by" column does not exist.

Each cell comes from the code. `none found` means a search of the repository found no writer or no reader. It does not prove there is none.

## Schemas with a `lucid-lab.<name>.v<N>` marker

"Generated" is yes when a script writes the record and nobody edits it by hand.

| Schema name | Written by | Read by | Where the record lives | Generated |
|---|---|---|---|---|
| `lucid-lab.analysis-checkpoint.v1` | `skills/track-changes/scripts/journal.py` `save` | `skills/track-changes/scripts/journal.py` `validate_checkpoint` | `<analysis>/journal/checkpoints/<digest>.json` | yes |
| `lucid-lab.analysis-journal.v1` | `skills/track-changes/scripts/journal.py` `collect` | `skills/track-changes/scripts/journal.py` `validate_checkpoint` (the checkpoint payload) | printed by `track_changes.py --journal --json`; also the payload inside each checkpoint | yes |
| `lucid-lab.approval-instance.v1` | `hooks/gate.py` `write_instance` | `skills/verify/scripts/verify.py` `load_instance`; `skills/track-changes/scripts/journal.py` `collect` | `.lucid-lab/approval-instances/<hash>/<id>.json` | yes |
| `lucid-lab.contract_alert.v1` | `skills/data-contract-check/scripts/data_contract_check.py` `alert` | none found that checks the marker (`skills/verify/scripts/verify.py` `contract_text` reads the alert fields) | inside `checks[].alerts` of a contract result | yes |
| `lucid-lab.contract_result.v1` | `skills/data-contract-check/scripts/data_contract_check.py` `build_result`; `skills/verify/scripts/manuscript_audit.py` `make_result`; `skills/verify/scripts/method_fidelity.py` `envelope` | `skills/verify/scripts/verify.py` `read_result` | the path given to `--result-json`; also printed to the terminal | yes |
| `lucid-lab.data_contract.v1` | none found (written by hand, or translated from a lucid-coder contract per `skills/data-contract-check/SKILL.md`) | `skills/data-contract-check/scripts/data_contract_check.py` `run_contract` (also accepts the `mycelium.` and `mycelium-extra.` ids) | the path given to `--contract` | no |
| `lucid-lab.data-profile-request.v1` | none found (written by hand, per `skills/data-contract-check/SKILL.md`) | `skills/data-contract-check/scripts/data_contract_check.py` `read_profile_spec` | the path given to `--profile-spec` | no |
| `lucid-lab.data-profile.v1` | `skills/data-contract-check/scripts/data_contract_check.py` `profile_result` | none found | printed by `--profile-only --json` | yes |
| `lucid-lab.design_expectations.v1` | none found (written by hand, per `docs/validation-recipes.md`) | `skills/verify/scripts/method_fidelity.py` `compare` | the path given to `method_fidelity.py` | no |
| `lucid-lab.evidence-handoff.v1` | `hooks/evidence.py` `project`, called by `skills/verify/scripts/records.py` `_write_bundle` | `skills/track-changes/scripts/journal.py` `collect` | `<analysis>/provenance/evidence-<hash>.json` | yes |
| `lucid-lab.executed_model.v1` | none found under `hooks/`, `skills/` or `opencode/`; `tests/eval/sc_analysis_simulation.R` `record_model` builds one for a simulation | `skills/verify/scripts/method_fidelity.py` `compare` | the path given to `method_fidelity.py` | no |
| `lucid-lab.fit_design.v1` | `tests/fixtures/sc-conventions/extract_design.py` `extract_design`; `tests/fixtures/sc-conventions/extract_design.R` | `skills/verify/scripts/method_fidelity.py` `compare` | the path the fitting script gives the snippet | yes |
| `lucid-lab.focus.v1` | `hooks/focus.py` `change` (saved by `_save`) | `hooks/focus.py` `read` | `.lucid-lab/focus/<session>.json` | yes |
| `lucid-lab.harness.v1` | `hooks/harness.py` `set_harness`; `skills/init/scripts/gate_init.py` `write_harness` | `hooks/harness.py` `load_harness`; `hooks/guardrails.py`; `hooks/runtime.py`; `hooks/goal_bridge.py`; `skills/init/scripts/gate_init.py` `diagnose` | `.lucid-lab/harness.json` | no (written by `mode harness` or `init --harness`; editable by hand) |
| `lucid-lab.manuscript_checks.v1` | `skills/new-analysis/scripts/new_analysis.py` `manuscript_files` | `skills/verify/scripts/manuscript_audit.py` `observe` | `<analysis>/config/manuscript_checks.json` | no (the scaffold writes it, you edit it) |
| `lucid-lab.method_expectations.v1` | none found under `hooks/`, `skills/` or `opencode/`; `tests/eval/sc_analysis_simulation.R` builds one for a simulation | `skills/verify/scripts/method_fidelity.py` `compare` | the path given to `method_fidelity.py` | no |
| `lucid-lab.mode.v1` | `hooks/mode.py` `set_mode` | `hooks/mode.py` `resolve`; `hooks/gate.py`; `hooks/antigravity.py`; `hooks/guardrails.py`; `hooks/whereami.py` | `.lucid-lab/mode/<session>.json` and `.lucid-lab/mode/repo.json` | yes |
| `lucid-lab.models.v1` | none found (optional user-edited config) | `hooks/model_tier.py` `load_models_doc`; `hooks/guardrails.py` | `.lucid-lab/models.json` | no |
| `lucid-lab.presend-check.v1` | `skills/plan-review/scripts/presend_check.py` `analyse` | none found | printed by `presend_check.py --json` | yes |
| `lucid-lab.receipt.v1` | `hooks/gate.py` `on_post` | `hooks/gate.py` `read_receipts_checked`; `skills/track-changes/scripts/journal.py` `collect`; `skills/iterate/scripts/tree.py` `receipt_line`; `skills/verify/scripts/records.py` `provenance_receipts` | `.lucid-lab/receipts.jsonl`; `verify write` copies the lines to `<analysis>/provenance/receipts-<hash>.jsonl` | yes |
| `lucid-lab.review-consent.v1` | `hooks/gate.py` `packet_consent` | `skills/plan-review/scripts/review_packet.py` `check_consent` | `.lucid-lab/review-consent/<digest>.json` | yes |
| `lucid-lab.review-packet.v1` | `skills/plan-review/scripts/review_packet.py` `prepare` | `skills/plan-review/scripts/review_packet.py` `load` | `.lucid-lab/review-packets/<digest>/manifest.json` | yes |
| `lucid-lab.rule-envs.v1` | `skills/verify/scripts/records.py` `_write_bundle` | none found | `<analysis>/provenance/rule-envs-<hash>.json` | yes |
| `lucid-lab.run-crate.v1` | `skills/verify/scripts/crate.py` `build` (as `mx:schema` inside the crate) | none found | `<analysis>/provenance/crate-<hash>/ro-crate-metadata.json` | yes |
| `lucid-lab.sample_ledger.v1` | none found (written by hand, starting from `skills/core/templates/samples.ledger.json`) | `skills/data-contract-check/scripts/data_contract_check.py` `ledger_contract` (also accepts the `mycelium.` and `mycelium-extra.` ids) | the path given to `--ledger` | no |
| `lucid-lab.spawn.v1` | `hooks/guardrails.py` `_record_spawn` | `hooks/guardrails.py` `_check_swarm_kill` | `.lucid-lab/spawns.jsonl` | yes |
| `lucid-lab.track-changes.v1` | `skills/track-changes/scripts/track_changes.py` `collect` | none found | printed by `track_changes.py --json`; `write_outputs` saves it as `.lucid-lab/track-changes/<analysis>/snapshot.json` | yes |
| `lucid-lab.validation-record.v1` | `skills/verify/scripts/records.py` `_write_bundle` | `skills/verify/scripts/verify.py` `refs` (reads the file; no check of the marker found) | `<analysis>/provenance/validation-<hash>.json` | yes |
| `lucid-lab.write-consent.v1` | `hooks/gate.py` `write_consent` | `hooks/gate.py` `pending_writes` (checks that the file exists; does not read the marker) | `.lucid-lab/write-consent/<id>.json` | yes |
| `lucid-lab.write-pending.v1` | `hooks/confirm_write.py` `prepare` | `hooks/gate.py` `pending_writes`, `write_consent` | `.lucid-lab/write-pending/<id>.json` | yes |

## Other marker forms

These facts sit outside the table above. Each line gives the file and line where the form shows up.

| Form | Where it shows up | Fact |
|---|---|---|
| `mx-eval-adjudications/1` | `tests/eval/examples/synthetic-adjudications.json:2` | a `schema` value in the synthetic adjudication example |
| `mx-eval-rubric/1` | `tests/eval/rubric.json:2` | a `schema` value in the rubric |
| `mx-eval-scenarios/1` | `tests/eval/scenarios.json:2` | a `schema` value in the scenarios file |
| `"version": 1` | `hooks/validation.py:52` | `read_block` reads `version` from the plan's comment blocks and refuses any value other than the module's `VERSION` |

## Convention 2: records that carry `schema_version: 1`

From 1.0.0-rc.1 these records carry the integer field `schema_version` with the value 1. A reader accepts a record without it, so a record written before the field existed stays valid.

- `approvals/<hash>.json`
- each plan entry in `pending/<session>.json`
- each `repins/<hash>.jsonl` line
- each `launches/` record
- each `gate-errors.jsonl` line
- `tools.json`
- `provenance/complete-<hash>.json`
- each per-corpus summary of `tests/bench/score_gate.py --json`

## Frozen with no marker yet

- `script-pins/<hash>.json` and `loop_guard_hashes.json`: path-keyed maps. The marker form is open (TODO-UD-63-maps).
- The non-JSON files: `plan-<hash>.md`, `outputs-<hash>.tsv`, `lint-<hash>.txt`, `env-<hash>.txt`, `pip-<hash>.txt`, `PROVENANCE.md` and `verify-<hash>.md`.

## Unmarked

| File | Fact |
|---|---|
| `plans/tree.jsonl` | `skills/iterate/scripts/tree.py:46` names the log; each line is an event with no marker. Not frozen: its 1.x column in [State files](state-files.md) is No. |
| `resume.json` | `hooks/resume_run.py:21` names `.lucid-lab/resume.json`; `save` writes it. Its 1.x status is Yes (UD-62). |
| `spawn-reservations.jsonl` | `hooks/harness.py` names `.lucid-lab/spawn-reservations.jsonl`; ephemeral 60 s TTL PreToolUse spawn reservations with no schema marker. Not frozen: its 1.x column in [State files](state-files.md) is No. |

## Generated, do not edit

A script writes each of these and nobody edits it by hand.

- `PROVENANCE.md`
- `verify-<hash>.md`
- the track-changes `brief.md` and `report.html`
- `docs/scenario/facts.json`
