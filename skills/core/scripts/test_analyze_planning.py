"""Contract tests for who plans an analysis.

grill owns planning and analyze owns execution (H4 of the 2026-12-19 review).
analyze hands new work to grill when the repository has a gate. With no gate it
shows a short labelled-default plan and runs. The coverage lists analyze walks
there, and grill's own lists, hold the same corrected scientific rules.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import data_contract_check

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
ANALYZE = PLUGIN_ROOT / "skills" / "analyze" / "SKILL.md"
REFERENCES = PLUGIN_ROOT / "skills" / "analyze" / "references"
GRILL = PLUGIN_ROOT / "skills" / "grill"
DECISIONS = REFERENCES / "analysis-decisions.md"
FAILURE_MODES = REFERENCES / "planning-failure-modes.md"
GRILL_DECISIONS = GRILL / "references" / "analysis-decisions.md"
GRILL_MODES = GRILL / "references" / "llm-failure-modes.md"
TEMPLATE = PLUGIN_ROOT / "skills" / "core" / "templates" / "analysis-readme.md"
SCILINTR_GUIDE = PLUGIN_ROOT / "skills" / "core" / "references" / "scilintr-guide.md"
REVIEW_DIR = PLUGIN_ROOT / "skills" / "core" / "references" / "review"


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
    assert f"(step {planning + 1})" in _flat(ANALYZE)
    # The decisions list must cite the contract step; the failure modes cite none.
    for reference, expected in ((DECISIONS, {contract + 1}), (FAILURE_MODES, set())):
        cited = re.findall(r"step (\d+) of analyze|analyze step (\d+)", _flat(reference))
        assert {int(a or b) for a, b in cited} == expected, reference.name


def test_gated_repository_hands_new_work_to_grill() -> None:
    step = _planning_step()
    assert "`.lucid-lab/gate.json`" in step
    # `gate off` and a legacy folder leave the gate off, as in hooks/gate.py.
    assert "`.lucid-lab/off.json` does not" in step
    assert "`.mycelium-extra/gate.json` alone leaves it off" in step
    assert "was given while the gate is off" in step
    gated = _branch("- **Gate on")
    assert "/lucid-lab:grill" in gated and "../grill/SKILL.md" in gated
    assert "Write no plan of your own" in gated


def test_ungated_plan_is_shown_first_and_waits_on_impactful_choices() -> None:
    ungated = _branch("- **No gate")
    assert "hold no planning interview" in ungated
    # Review of H4: defaulted filters or models must not run before the user sees them.
    assert "is never `default`" in ungated
    assert "make it a `user` row" in ungated
    assert "If a row is still to confirm, stop and wait" in ungated
    assert "skip planning or just run it, do not wait" in ungated
    # A skip accepts the recommendation; it never relabels an impactful choice.
    assert "each open row stays `user`" in ungated
    assert "default: planning skipped" not in ungated
    # Live test: a plan written after the run hid the defaults from the user.
    assert "Your first message is a short plan" in ungated
    assert "before you create a file or run anything" in ungated
    for source in ("`repo: <path>`", "`default: <reason>`", "`user`"):
        assert source in ungated
    assert "Main risk" in ungated
    assert "did not state" in ungated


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
    assert "../check-first/SKILL.md" in text
    assert "`unsupported: no inspected figure`" in text


def test_contract_is_saved_without_a_gate_approval_too() -> None:
    assert "or confirmed, skipped or without open rows (no gate)" in _flat(ANALYZE)
    skill = _flat(PLUGIN_ROOT / "skills" / "data-contract-check" / "SKILL.md")
    assert "or settled (no gate: confirmed, skipped or without open rows)" in skill


def test_probe_results_never_become_contract_expectations() -> None:
    # Codex P1 on #114: a value read from the table and copied into the
    # contract checks the data against itself and always passes.
    assert "A probe's output is an observation" in _flat(GRILL / "SKILL.md")
    assert "never from a probe of the table the contract checks" in _flat(GRILL_DECISIONS)
    assert "never from a first look at the data" in _flat(ANALYZE)


both_decisions = pytest.mark.parametrize("path", [DECISIONS, GRILL_DECISIONS], ids=["analyze", "grill"])


@both_decisions
def test_unit_of_replication_follows_the_assigned_unit(path: Path) -> None:
    # Codex P1 on #114: a cell-versus-donor rule pseudoreplicates pooled
    # perturbation screens and has no answer for designs without donors.
    row = next(
        line for line in path.read_text(encoding="utf-8").splitlines()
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


@pytest.mark.parametrize("path, modes_path", [(DECISIONS, FAILURE_MODES), (GRILL_DECISIONS, GRILL_MODES)],
                         ids=["analyze", "grill"])
def test_inherited_scientific_rows_hold_for_their_edge_cases(path: Path, modes_path: Path) -> None:
    # Codex CLI round 6 found four rows (most inherited from upstream) whose
    # blanket rules are wrong for a common design.
    decisions = path.read_text(encoding="utf-8")
    model = next(l for l in decisions.splitlines() if l.startswith("| Model or test |"))
    assert "no colliders or mediators" not in model
    assert "direct effect" in model
    # Codex P2: collider and mediator rules are for causal estimands; a
    # predictive model picks features by availability and leakage.
    assert "causal estimand" in model and "prediction time" in model
    modes = modes_path.read_text(encoding="utf-8")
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
    declaring = " ".join(_section(path, "## Declaring a data check").split())
    assert "per-unit table" in declaring
    # Codex P2: `within` covers repeated measures such as visits, so a
    # longitudinal table keeps the check instead of dropping it.
    assert "`within`" in declaring and "visit" in declaring
    assert "the model's grouping term is the check" not in declaring


@both_decisions
def test_contract_rows_follow_the_contract_guides_applicability(path: Path) -> None:
    # The contract guide skips exploratory plots; the plan must not promise a
    # check that step 6 will never run.
    declaring = " ".join(_section(path, "## Declaring a data check").split())
    assert "statistical test or model" in declaring
    assert "Exploratory plots" in declaring
    guide = _flat(PLUGIN_ROOT / "skills" / "core" / "references" / "data-contract-check.md")
    assert "Skip it for exploratory plots" in guide


@both_decisions
def test_coverage_list_names_every_pre_run_decision_point(path: Path) -> None:
    decisions = path.read_text(encoding="utf-8")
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
    # Upstream cites data-contract kinds and tools mycelium does not have.
    # A plan must never claim a check runs when it does not.
    text = FAILURE_MODES.read_text(encoding="utf-8")

    def cited(tool: str) -> set[str]:
        # "tool (`a`, `b`: what it covers)": every name before the colon.
        names: set[str] = set()
        for inside in re.findall(rf"{tool} \(([^)]*)\)", text):
            names |= set(re.findall(r"`([^`]+)`", inside.split(":", 1)[0]))
        return names

    kinds = cited("data-contract-check")
    assert {"schema", "cohort", "unit_of_replication"} <= kinds
    shipped = set(data_contract_check.KIND_KEYS)
    assert kinds <= shipped, kinds - shipped
    guide = SCILINTR_GUIDE.read_text(encoding="utf-8")
    rules = cited("scilintr")
    assert len(rules) >= 5, rules
    for rule in rules:
        assert f"`{rule}`" in guide, rule
    reviews = set(re.findall(r"review: `([^`]+)`", text))
    assert reviews, "expected at least one review checklist citation"
    for review in reviews:
        assert (REVIEW_DIR / f"{review}.md").is_file(), review
    # No shipped check covers a whole mode, so every citation is qualified.
    # An unqualified one is how two overclaims slipped in during review.
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    checks = [row.rstrip(" |").rsplit(" | ", 1)[1] for row in rows]
    for check in checks:
        if check in {"Check", "---"}:
            continue
        for part in check.split("; "):
            assert part.startswith(("partial: ", "none", "cross-ref: ", "review: ")), check
    # scilintr lints Python and R, not shell runners: a row that names shell
    # suppression can credit it only in part.
    swallowed = next(line for line in text.splitlines() if line.startswith("| Swallowed errors"))
    assert "partial: scilintr" in swallowed and "run.sh" in swallowed
    # Code-level failures are the review checklist's job; point there.
    assert "skills/core/references/review/llm-failure-modes.md" in text


def test_port_drops_mycelium_extra_only_machinery_and_credits_the_author() -> None:
    for path in (DECISIONS, FAILURE_MODES):
        text = _flat(path)
        for absent in (
            ".lucid-lab",
            "approval gate",
            "approve plan",
            "lucid-coder",
            "plot-first",
            "track-changes",
            "biology-skills",
            "`verify`",
        ):
            assert absent not in text, (path.name, absent)
        assert "Mikhael Manurung" in text
        assert "mycelium-extra" in text
