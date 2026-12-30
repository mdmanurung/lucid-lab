"""Contract tests for who plans an analysis.

grill owns all planning (gate on or off) and analyze owns execution (H4 of the
2026-12-19 review, completed in Tier B4 on 2026-12-26). analyze routes new work
to grill, keeps no duplicate no-gate planner or duplicated checklist copies of
its own, and links directly to grill's canonical analysis-decisions and
llm-failure-modes references.
"""

from __future__ import annotations

import re
from pathlib import Path

import data_contract_check

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
ANALYZE = PLUGIN_ROOT / "skills" / "analyze" / "SKILL.md"
REFERENCES = PLUGIN_ROOT / "skills" / "analyze" / "references"
GRILL = PLUGIN_ROOT / "skills" / "grill"
GRILL_DECISIONS = GRILL / "references" / "analysis-decisions.md"
GRILL_MODES = GRILL / "references" / "llm-failure-modes.md"
TEMPLATE = PLUGIN_ROOT / "skills" / "core" / "templates" / "analysis-readme.md"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _steps(path: Path) -> list[str]:
    """Top-level numbered steps of a SKILL.md, in order."""
    return re.findall(r"^\d+\. (.+)$", path.read_text(encoding="utf-8"), re.M)


def _section(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    body = text.split(heading, 1)[1]
    return re.split(r"^## ", body, maxsplit=1, flags=re.M)[0]


def _planning_step() -> str:
    return next(s for s in _steps_full(ANALYZE) if "Get the plan" in s)


def _steps_full(path: Path) -> list[str]:
    """Top-level numbered steps with their indented lines."""
    text = path.read_text(encoding="utf-8").split("## Steps", 1)[1]
    return re.split(r"^(?=\d+\. )", text, flags=re.M)


def _branch(marker: str) -> str:
    return next(l for l in _planning_step().splitlines() if l.strip().startswith(marker))


def test_analyze_plans_before_creating_or_running_anything() -> None:
    steps = _steps(ANALYZE)
    planning = next(i for i, s in enumerate(steps) if "Get the plan" in s)
    create = next(i for i, s in enumerate(steps) if s.startswith("**New analysis**"))
    contract = next(i for i, s in enumerate(steps) if "data assumptions" in s)
    assert planning < create < contract
    flat = _flat(ANALYZE)
    assert f"(step {planning + 1})" in flat
    # analyze points directly at grill's single-source references (no duplicate copies).
    assert "../grill/references/analysis-decisions.md" in flat
    assert "../grill/references/llm-failure-modes.md" in flat
    assert not (REFERENCES / "analysis-decisions.md").exists()
    assert not (REFERENCES / "planning-failure-modes.md").exists()


def test_analyze_routes_all_planning_to_grill() -> None:
    step = _planning_step()
    assert "`.lucid-lab/gate.json`" in step
    # `gate off` and a legacy folder leave the gate off, as in hooks/gate.py.
    assert "`.lucid-lab/off.json` does not" in step
    assert "`.mycelium-extra/gate.json` alone leaves it off" in step
    assert "was given while the gate is off" in step
    routed = _branch("- **All planning routes to `grill`")
    assert "/lucid-lab:grill" in routed and "../grill/SKILL.md" in routed
    assert "Write no plan of your own" in routed
    assert "grill section 4" in routed
    assert "- **No gate:" not in step


def test_analyze_has_no_chat_confirmed_planning_flow() -> None:
    assert not (REFERENCES / "planning.md").exists()
    text = _flat(ANALYZE)
    for gone in ("planning discussion", "confirm before anything runs", "planning.md"):
        assert gone not in text


def test_planning_record_values_match_template_and_gate() -> None:
    field = "**Planning**:"
    assert f"{field} pending" in TEMPLATE.read_text(encoding="utf-8")
    step = _planning_step()
    assert "`discussed` or `skipped`" in step
    for value in ("discussed YYYY-MM-DD", "skipped YYYY-MM-DD"):
        assert f"`{field} {value}`" in _flat(ANALYZE)


def test_analyze_cites_figures_under_plot_first() -> None:
    text = _flat(ANALYZE)
    assert "../verify/references/plot-first.md" in text
    assert "`unsupported: no inspected figure`" in text


def test_contract_is_saved_without_a_gate_approval_too() -> None:
    assert "settled with gate off, or planning was explicitly skipped" in _flat(ANALYZE)
    skill = _flat(PLUGIN_ROOT / "skills" / "data-contract-check" / "SKILL.md")
    assert "or settled (no gate: confirmed, skipped or without open rows)" in skill


def test_probe_results_never_become_contract_expectations() -> None:
    # Codex P1 on #114: a value read from the table and copied into the
    # contract checks the data against itself and always passes.
    assert "A probe's output is an observation" in _flat(GRILL / "SKILL.md")
    assert "never from a probe of the table the contract checks" in _flat(GRILL_DECISIONS)
    assert "never from a first look at the data" in _flat(ANALYZE)


def test_unit_of_replication_follows_the_assigned_unit() -> None:
    # Codex P1 on #114: a cell-versus-donor rule pseudoreplicates pooled
    # perturbation screens and has no answer for designs without donors.
    row = next(
        line for line in GRILL_DECISIONS.read_text(encoding="utf-8").splitlines()
        if line.startswith("| Unit of replication |")
    )
    assert "otherwise the donor is" not in row
    assert "independently assigned" in row
    # Codex P2: observational contrasts assign nothing; the participant is the
    # independently sampled unit.
    assert "independently sampled" in row
    assert "mixed model" in row and "aggregat" in row
    # Codex P2: aggregating to the assigned unit leaves the levels above it
    # (wells from one donor) correlated, so they still need a term.
    assert "after aggregating" in row
    assert "blocking term or random effect" in row
    # Codex P1 on #114: in a pooled screen the guide can be the condition;
    # blocking on it would absorb the effect being estimated.
    assert "never the condition being tested" in row
    # Codex P1 (CLI round 5): the mixed-model random effect belongs on the
    # assigned unit the measurements share, never on the cell itself.
    assert "random effect for the assigned unit" in row
    assert "`(1 | donor)`" in row
    # Round 6: a nested effect for repeated measures of one cell is fine in
    # addition; it must not replace the assigned-unit effect.
    assert "in place of the assigned-unit effect" in row


def test_inherited_scientific_rows_hold_for_their_edge_cases() -> None:
    # Codex CLI round 6 found four rows (most inherited from upstream) whose
    # blanket rules are wrong for a common design.
    decisions = GRILL_DECISIONS.read_text(encoding="utf-8")
    model = next(l for l in decisions.splitlines() if l.startswith("| Model or test |"))
    assert "no colliders or mediators" not in model
    assert "direct effect" in model
    # Codex P2: collider and mediator rules are for causal estimands; a
    # predictive model picks features by availability and leakage.
    assert "causal estimand" in model and "prediction time" in model
    modes = GRILL_MODES.read_text(encoding="utf-8")
    seeds = next(l for l in modes.splitlines() if l.startswith("| Non-determinism |"))
    assert "inside each worker" not in seeds
    assert "`future.seed = TRUE`" in seeds and "L'Ecuyer-CMRG" in seeds
    scores = next(l for l in modes.splitlines() if l.startswith("| Score read as probability |"))
    assert "over-representation" in scores and "GSEA" in scores
    # Round 7: many-to-one joins repeat keys on one side by design.
    join = next(l for l in modes.splitlines() if l.startswith("| Join duplication |"))
    assert "both sides" not in join and "intended cardinality" in join
    # Round 7: penalized models tolerate rank deficiency.
    formula = next(l for l in modes.splitlines() if l.startswith("| Formula is not the model |"))
    assert "unpenalized" in formula
    # Round 7: unit_of_replication blocks repeated rows per unit, so it runs
    # on the per-unit table, not on observations a mixed model keeps.
    declaring = " ".join(_section(GRILL_DECISIONS, "## Declaring a data check").split())
    assert "per-unit table" in declaring
    # Codex P2: `within` covers repeated measures such as visits, so a
    # longitudinal table keeps the check instead of dropping it.
    assert "`within`" in declaring and "visit" in declaring
    assert "the model's grouping term is the check" not in declaring


def test_contract_rows_follow_the_contract_guides_applicability() -> None:
    # The contract guide skips exploratory plots; the plan must not promise a
    # check that step 6 will never run.
    declaring = " ".join(_section(GRILL_DECISIONS, "## Declaring a data check").split())
    assert "statistical test or model" in declaring
    assert "Exploratory plots" in declaring
    guide = _flat(PLUGIN_ROOT / "skills" / "core" / "references" / "data-contract-check.md")
    assert "Skip it for exploratory plots" in guide


def test_coverage_list_names_every_pre_run_decision_point() -> None:
    decisions = GRILL_DECISIONS.read_text(encoding="utf-8")
    rows = re.findall(r"^\| ([^|]+?) \|", decisions, re.M)
    points = {row for row in rows if row not in {"Decision point", "---"}}
    assert {
        "Estimand and claim type",
        "Unit of replication",
        "Cohort and exclusions",
        "Input and matrix state",
        "Reference and identifiers",
        "QC thresholds",
        "Normalization and transformation",
        "Batch versus biology",
        "Annotation",
        "Model or test",
        "Multiplicity",
        "Leakage and circularity",
        "Validation and sensitivity",
        "Outputs and reporting",
    } <= points


def test_failure_modes_cite_only_checks_that_ship() -> None:
    text = GRILL_MODES.read_text(encoding="utf-8")
    shipped = set(data_contract_check.KIND_KEYS)
    for kind in ("sample_alignment", "identifiers", "h5ad_layer"):
        assert f"`{kind}`" in text
        assert kind in shipped
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    checks = [row.rstrip(" |").rsplit(" | ", 1)[1] for row in rows]
    for check in checks:
        if check in {"Check", "---"}:
            continue
        for part in check.split("; "):
            assert part.startswith(("data-contract-check", "partial: ", "none", "cross-ref: ", "planned: ")), check
