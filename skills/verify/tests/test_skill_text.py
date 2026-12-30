"""Run: python3 skills/verify/tests/test_skill_text.py

Skill text must work from a user's project: resolved script calls, names that exist, one lucid-coder finder."""
import glob
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SKILLS = os.path.join(ROOT, "skills")
sys.path.insert(0, os.path.join(SKILLS, "report", "scripts"))
import lucid_coder  # noqa: E402


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def skill_files():
    """Every file a skill shows the agent; data-contract-check is maintained apart."""
    found = []
    for pattern in ("*/SKILL.md", "*/references/*.md", "*/templates/*"):
        found += glob.glob(os.path.join(SKILLS, pattern))
    return [os.path.relpath(p, ROOT) for p in sorted(found)
            if os.path.isfile(p) and "data-contract-check" not in p and not p.endswith(".pyc")]


class SkillText(unittest.TestCase):
    def scan(self, pattern):
        return ["{}:{}: {}".format(rel, n, m.group(0)) for rel in skill_files()
                for n, line in enumerate(read(rel).splitlines(), 1) for m in re.finditer(pattern, line)]

    def test_script_calls_resolve_from_a_user_project(self):
        self.assertEqual(self.scan(r"(?<![\w/>])hooks/(?:ll(?:py)?|[a-z_]+\.py) [a-z-]"), [])
        self.assertEqual(self.scan(r"python3(?:\.\d+)? \"?skills/"), [])

    def test_every_named_skill_exists(self):
        skills = set(os.listdir(SKILLS))
        named = [(where, where.rsplit(":", 1)[1]) for where in self.scan(r"/lucid-lab:[a-z-]+")]
        self.assertEqual([w for w, name in named if name not in skills], [])
        self.assertEqual(self.scan(r"skills/analysis-report|plot-first skill|manuscript-audit`"), [])

    def test_relative_links_resolve(self):
        broken = []
        for rel in (f for f in skill_files() if "/templates/" not in f):
            prose = re.sub(r"`[^`]*`", "", read(rel))
            for target in re.findall(r"\]\((\.\.?/[^)#\s]+)", prose):
                if not os.path.exists(os.path.join(ROOT, os.path.dirname(rel), target)):
                    broken.append((rel, target))
        self.assertEqual(broken, [])

    def test_verify_manuscript_is_documented_with_its_required_option(self):
        for rel in skill_files():
            for line in read(rel).splitlines():
                if "verify manuscript --" in line:
                    self.assertIn("--config", line, rel)
        self.assertIn('"--config", required=True', read("skills", "verify", "scripts", "manuscript_audit.py"))

    def test_transfer_waits_for_confirmation(self):
        text = read("skills", "core", "references", "transfer.md")
        self.assertNotRegex(text, r"(?i)automatically[* ]+(apply|append)")
        self.assertIn("Wait for the answer", text)

    def test_core_transfer_mode_waits_for_confirmation(self):
        text = read("skills", "core", "references", "modes-detail.md")
        section = text.split("## Mode: `transfer`")[1].split("## Mode:")[0]
        self.assertIn("write only what the user confirms", section)

    def test_core_leaves_writes_to_the_standalone_skills(self):
        rows = {line.split("`")[1]: line for line in read("skills", "core", "SKILL.md").splitlines()
                if line.startswith("| `")}
        self.assertIn("/lucid-lab:decision-status", rows["decision-status"])
        self.assertIn("../ideas/SKILL.md", rows["todo-idea"])
        self.assertIn("references/data-ingest-conventions.md", rows["ingest"])
        self.assertIn("references/transfer.md", rows["transfer"])
        self.assertIn("wait for a yes", rows["living-init"])
        self.assertNotIn("network/community-contributed", read("skills", "core", "references", "modes-detail.md"))
        for rel in ("skills/core/references/decision-status.md", "skills/ideas/SKILL.md"):
            self.assertRegex(read(rel), r"confirm_write\.py prepare --kind (decision-status|idea-triage)", rel)

    def test_core_mode_details_point_at_their_owner(self):
        text = read("skills", "core", "references", "modes-detail.md")
        for mode, target in (
            ("ingest", "<skill-dir>/references/data-ingest-conventions.md"),
            ("transfer", "<skill-dir>/references/transfer.md"),
            ("migrate", "<skill-dir>/../init/SKILL.md"),
            ("todo-idea", "<skill-dir>/../ideas/SKILL.md"),
        ):
            section = text.split("## Mode: `%s`" % mode)[1].split("## Mode:")[0]
            self.assertIn(target, section, mode)
            self.assertNotRegex(section, r"(?m)^\d\. ", mode)

    def test_core_migrate_writes_only_on_request(self):
        row = next(line for line in read("skills", "core", "SKILL.md").splitlines() if line.startswith("| `migrate`"))
        self.assertIn("only when the user typed this mode or says yes", row)
        self.assertIn("NEEDS YOU", read("skills", "init", "SKILL.md"))

    def test_decision_rules_have_one_copy(self):
        skill = read("skills", "decision-status", "SKILL.md")
        self.assertIn("../core/references/decision-status.md", skill)
        self.assertIn("explicit supersession, scope match, compatible entries, contested", skill)
        self.assertNotIn("**Scope match.**", skill)
        self.assertIn("**Compatible entries**", read("docs", "reference", "skills", "decision-status.md"))


class Finder(unittest.TestCase):
    def setUp(self):
        self.config = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.config)
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.config})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("LL_LUCID_CODER_ROOT", None)

    def install(self, *parts):
        path = os.path.join(self.config, *parts)
        os.makedirs(os.path.join(path, "scripts"))
        open(os.path.join(path, "scripts", "rules.js"), "w").close()
        return path

    def test_cache_fallback_takes_the_highest_version(self):
        self.install("plugins", "cache", "lucid-coder", "lucid-coder", "0.9.0")
        newest = self.install("plugins", "cache", "lucid-coder", "lucid-coder", "0.10.0")
        self.assertEqual(lucid_coder.root(), newest)

    def test_user_scope_install_wins_and_override_beats_it(self):
        user, project = self.install("user"), self.install("project")
        os.makedirs(os.path.join(self.config, "plugins"))
        with open(os.path.join(self.config, "plugins", "installed_plugins.json"), "w") as handle:
            json.dump({"plugins": {"lucid-coder@x": [{"scope": "project", "installPath": project},
                                                     {"scope": "user", "installPath": user}]}}, handle)
        self.assertEqual(lucid_coder.root(), user)
        with mock.patch.dict(os.environ, {"LL_LUCID_CODER_ROOT": ""}):
            self.assertIsNone(lucid_coder.root())


if __name__ == "__main__":
    unittest.main()
