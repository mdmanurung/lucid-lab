"""Verification suite for the PLOS Comput Biol scientific rigor standard and 4-layer validation recipe."""

import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "hooks"))
import gate  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, "skills", "verify", "scripts"))
import verify  # noqa: E402

verify.gate = gate

PLOS_DOIS = (
    "10.1371/journal.pcbi.1011319",
    "10.1371/journal.pcbi.1011767",
    "10.1371/journal.pcbi.1013588",
    "10.1371/journal.pcbi.1014627",
    "10.1371/journal.pcbi.1014882",
    "10.1371/journal.pcbi.1015015",
)

RECIPE_CHECKS = (
    "L1.1", "L1.2", "L1.3", "L1.4",
    "L2.1", "L2.2", "L2.3", "L2.4", "L2.5",
    "L3.1", "L3.2", "L3.3", "L3.4",
    "L4.1", "L4.2", "L4.3", "L4.4",
)

EXTENDED_SKILLS = (
    "core",
    "grill",
    "new-analysis",
    "plan-review",
    "codex-review",
    "check-first",
    "verify",
    "diagnose-result",
    "report",
    "handoff",
    "harden",
)


def read_repo_file(*parts):
    path = os.path.join(ROOT, *parts)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def parse_frontmatter(text):
    parts = text.split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        return {}
    keys = {}
    for line in parts[1].splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition(":")
            keys[k.strip()] = v.strip()
    return keys


class PlosRigorStandardTests(unittest.TestCase):
    def test_scientific_rigor_reference_exists_and_is_linked(self):
        rigor_path = os.path.join(ROOT, "skills", "core", "references", "scientific-rigor.md")
        self.assertTrue(os.path.isfile(rigor_path), "missing skills/core/references/scientific-rigor.md")
        core_skill = read_repo_file("skills", "core", "SKILL.md")
        self.assertIn("references/scientific-rigor.md", core_skill)

    def test_scientific_rigor_cites_dois_and_covers_17_rules(self):
        text = read_repo_file("skills", "core", "references", "scientific-rigor.md")
        for doi in PLOS_DOIS:
            self.assertIn(doi, text, f"missing PLOS DOI {doi}")

        for term in (
            "Core Mandate",
            "exploratory",
            "analysis-pipeline",
            "reusable-package",
            "Five Safes",
            "Limitations",
            "AI disclosure",
            "check-first",
            "receipt",
            "gap",
            "handoff",
            "harden",
            ".living/",
        ):
            self.assertRegex(text, re.compile(re.escape(term), re.IGNORECASE), f"missing term {term!r}")

        # Verify all 17 rules are numbered 1..17
        for n in range(1, 18):
            self.assertRegex(
                text,
                re.compile(rf"(?m)^(?:#+\s*(?:Rule\s*)?{n}\b|\*\*(?:Rule\s*)?{n}\b|{n}\.\s)"),
                f"missing rule {n}",
            )


class ValidationRecipeTemplateTests(unittest.TestCase):
    def test_template_exists_and_has_required_frontmatter(self):
        path = os.path.join(ROOT, "skills", "verify", "templates", "validation_recipe.md")
        self.assertTrue(os.path.isfile(path), "missing skills/verify/templates/validation_recipe.md")
        text = read_repo_file("skills", "verify", "templates", "validation_recipe.md")
        fm = parse_frontmatter(text)
        for key in ("recipe_id", "card_hash", "artifact_class", "status", "owner"):
            self.assertIn(key, fm, f"missing frontmatter key {key}")

    def test_template_has_sections_and_17_checks_at_gap(self):
        text = read_repo_file("skills", "verify", "templates", "validation_recipe.md")
        for heading in (
            "Pre-Specified Claims & Acceptance Criteria",
            "Layer 1: Implementation Verification",
            "Layer 2: Biological / Scientific Validation",
            "Layer 3: Parameter Robustness & Sensitivity",
            "Layer 4: Clean-Environment Reproducibility",
            "Summary & Gap Rollup",
            "Accepted Gaps & Known Limitations",
        ):
            self.assertIn(heading, text)

        # 4-column Pre-Specified Claims & Acceptance Criteria table
        claims_section = text.split("Pre-Specified Claims & Acceptance Criteria", 1)[1].split("##", 1)[0]
        header_line = next((ln for ln in claims_section.splitlines() if ln.strip().startswith("|")), "")
        cols = [c.strip() for c in header_line.strip().strip("|").split("|")]
        self.assertEqual(len(cols), 4, f"expected 4-column claims table, got {cols}")
        for required_col in ("Claim ID", "Provenance", "Required Layers"):
            self.assertTrue(
                any(required_col in c for c in cols),
                f"missing column {required_col!r} in {cols}",
            )

        for check_name in (
            "Positive control",
            "Negative / null control",
            "Statistical assumption audit",
            "Data leakage check",
            "Hyperparameter / threshold sweep",
            "Fresh-environment execution",
            "Output equivalence",
            "Minimal runnable example",
        ):
            self.assertIn(check_name, text, f"missing check name {check_name!r}")

        for rollup_prefix in (
            "Layer 1 (Implementation):",
            "Layer 2 (Biological):",
            "Layer 3 (Robustness):",
            "Layer 4 (Clean-Env):",
        ):
            self.assertIn(rollup_prefix, text, f"missing rollup line {rollup_prefix!r}")

        for check_id in RECIPE_CHECKS:
            # Match a line/table row containing the check ID and `gap`
            pattern = re.compile(rf"(?m)^.*\b{re.escape(check_id)}\b.*`gap`.*$")
            self.assertRegex(text, pattern, f"{check_id} missing or not initialized to `gap`")


class DocsIntegrationTests(unittest.TestCase):
    def test_validation_recipes_doc_links_template_and_keeps_6_bindings(self):
        text = read_repo_file("docs", "validation-recipes.md")
        self.assertIn("validation_recipe.md", text)
        for layer in ("L1", "L2", "L3", "L4"):
            self.assertIn(layer, text, f"missing {layer} in docs/validation-recipes.md")
        blocks = re.findall(r"<!--\s*validation-bindings\b.*?-->", text, re.DOTALL)
        self.assertEqual(len(blocks), 6, "docs/validation-recipes.md must keep exactly 6 validation-bindings blocks")

    def test_develop_a_package_has_antislop_gate_and_layer_4_4(self):
        text = read_repo_file("docs", "guides", "develop-a-package.md")
        self.assertRegex(text, re.compile(r"Anti-slop pre-release gate", re.IGNORECASE))
        self.assertIn("4.4", text)
        self.assertIn("<2 min", text)

    def test_docs_and_readme_link_validation_recipes(self):
        for rel_path in (
            "README.md",
            "index.md",
            os.path.join("docs", "start", "first-plan.md"),
            os.path.join("docs", "plan.md"),
            os.path.join("docs", "verify.md"),
            os.path.join("docs", "verification.md"),
        ):
            text = read_repo_file(rel_path)
            self.assertIn("validation-recipes.md", text, f"{rel_path} missing link to validation-recipes.md")


class ExtendedSkillsTests(unittest.TestCase):
    def test_all_11_skills_exist_and_reference_rigor_or_recipe(self):
        for skill in EXTENDED_SKILLS:
            text = read_repo_file("skills", skill, "SKILL.md")
            if skill == "core":
                self.assertIn("references/scientific-rigor.md", text)
            elif skill == "harden":
                self.assertIn("validation_recipe.md", text)
            else:
                self.assertIn("scientific-rigor.md", text, f"skills/{skill}/SKILL.md missing scientific-rigor.md link")

    def test_planning_and_review_skills_extensions(self):
        grill = read_repo_file("skills", "grill", "SKILL.md")
        brief_fmt = read_repo_file("skills", "grill", "references", "brief-format.md")
        for text in (grill, brief_fmt):
            self.assertIn("validation_recipe.md", text)
            self.assertIn("exploratory", text)
            self.assertIn("analysis-pipeline", text)
            self.assertIn("reusable-package", text)

        new_analysis = read_repo_file("skills", "new-analysis", "SKILL.md")
        plan_tpl = read_repo_file("skills", "new-analysis", "templates", "PLAN.md")
        self.assertIn("validation_recipe.md", new_analysis)
        self.assertIn("Artifact class", plan_tpl)
        for cls in ("exploratory", "analysis-pipeline", "reusable-package"):
            self.assertIn(cls, plan_tpl)
        expected_goal = "[The question and, for scientific work, the estimand or contrast.]"
        after_obj = plan_tpl.split("## Objective", 1)[1]
        first_nonempty = next((ln.strip() for ln in after_obj.splitlines() if ln.strip()), "")
        self.assertEqual(first_nonempty, expected_goal)
        self.assertFalse(first_nonempty.startswith("Artifact class:"))

        brief_sample = (
            f"**Objective.** {expected_goal}\n\n"
            "Artifact class: analysis-pipeline\n"
        )
        goal = gate.card_goal(brief_sample)
        obj = verify.plan_objective(brief_sample)
        self.assertEqual(goal, expected_goal)
        self.assertEqual(obj, expected_goal)
        self.assertFalse(goal.startswith("Artifact class:"))
        self.assertFalse(obj.startswith("Artifact class:"))

        plan_review = read_repo_file("skills", "plan-review", "SKILL.md")
        self.assertIn("default:", plan_review)
        self.assertIn("Five Safes", plan_review)

        codex_review = read_repo_file("skills", "codex-review", "SKILL.md")
        self.assertIn("default:", codex_review)
        self.assertIn("Five Safes", codex_review)
        self.assertIn("/lucid-lab:harden", codex_review)

        check_first = read_repo_file("skills", "check-first", "SKILL.md")
        self.assertIn("Five Safes", check_first)
        self.assertIn("gap", check_first)

    def test_verify_and_lifecycle_skills_extensions(self):
        verify_skill = read_repo_file("skills", "verify", "SKILL.md")
        self.assertIn("templates/validation_recipe.md", verify_skill)
        self.assertIn("gap", verify_skill)

        diagnose = read_repo_file("skills", "diagnose-result", "SKILL.md")
        self.assertIn("validation_recipe.md", diagnose)
        self.assertIn("/lucid-lab:harden", diagnose)

        report = read_repo_file("skills", "report", "SKILL.md")
        report_qmd = read_repo_file("skills", "new-analysis", "templates", "report.qmd")
        for text in (report, report_qmd):
            self.assertRegex(text, re.compile(r"Limitations", re.IGNORECASE))
            self.assertRegex(text, re.compile(r"AI disclosure", re.IGNORECASE))

        handoff = read_repo_file("skills", "handoff", "SKILL.md")
        self.assertIn("card", handoff)
        self.assertIn("gap", handoff)

        harden = read_repo_file("skills", "harden", "SKILL.md")
        self.assertIn("validation_recipe.md", harden)
        self.assertIn(".living/", harden)


class VisualizationTargetsAndReadmeTests(unittest.TestCase):
    def test_visualization_style_exists_and_is_linked(self):
        viz_path = os.path.join(ROOT, "skills", "core", "references", "visualization-style.md")
        self.assertTrue(os.path.isfile(viz_path), "missing skills/core/references/visualization-style.md")
        viz = read_repo_file("skills", "core", "references", "visualization-style.md")
        for term in (
            "hadley-viz",
            "figure-style",
            "PaCMAP",
            "PCA",
            "Boxplots",
            "Violins",
            "Scatter",
            "Heatmaps",
            "coord_cartesian",
            "unitless",
        ):
            self.assertRegex(viz, re.compile(re.escape(term), re.IGNORECASE), f"missing {term!r} in visualization-style.md")
        self.assertRegex(viz, re.compile(r"donor|replication unit", re.IGNORECASE))
        self.assertRegex(viz, re.compile(r"bare violin", re.IGNORECASE))
        self.assertRegex(viz, re.compile(r"diverging", re.IGNORECASE))

        for skill in ("core", "new-analysis", "analyze", "check-first", "report"):
            text = read_repo_file("skills", skill, "SKILL.md")
            self.assertIn("visualization-style.md", text, f"skills/{skill}/SKILL.md missing visualization-style.md link")

    def test_workflow_guide_documents_targets_rules(self):
        wf = read_repo_file("skills", "core", "references", "workflow-guide.md")
        for term in ("_targets.R", "tar_target", 'format = "file"'):
            self.assertIn(term, wf, f"workflow-guide.md missing {term!r}")
        self.assertRegex(wf, re.compile(r"batch.?corrected|clustered", re.IGNORECASE))
        self.assertRegex(wf, re.compile(r"side-effect|write\.csv|write_tsv|saveRDS", re.IGNORECASE))

    def test_readme_satisfies_claim_ledger_and_codex_compatibility(self):
        readme = read_repo_file("README.md")
        for required in (
            ".living/claims.json",
            "strongly recommend",
            "claim-ledger.md",
            "codex plugin marketplace upgrade lucid-lab",
            "Codex 0.169.0",
            "binds each hook approval to the installed plugin's contents",
            "SESSION HANDOFF PATH",
            "trust the fourteen Lucid Lab command hooks",
        ):
            self.assertIn(required, readme, f"README.md missing {required!r}")

        for banned in (
            "needing review",
            "not the desktop app",
            "desktop-app slash command",
            "desktop app does not expose",
            "anything it could not check is shown as a gap",
            "Extra",
        ):
            self.assertNotIn(banned, readme, f"README.md contains banned phrase {banned!r}")


if __name__ == "__main__":
    unittest.main()
