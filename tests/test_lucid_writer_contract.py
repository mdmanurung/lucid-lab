"""Pin what lucid-writer reads from lucid-lab.

lucid-writer reads Extra's files by name and by column. A rename here breaks
it without a failing test on either side, so this test pins the names.
The parts that read lucid-writer's own text skip when it is not installed;
set LUCID_WRITER to a checkout or cache directory to point at another copy.

Run: python3 tests/test_lucid_writer_contract.py
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / "skills/verify/scripts/verify.py"
AUDIT = ROOT / "skills/verify/scripts/manuscript_audit.py"


def find_lucid_writer():
    """The lucid-writer a session loads, or None: $LUCID_WRITER, else the copy installed_plugins.json
    registers (user scope first, then the latest update). An unregistered cache folder is never read."""
    def ready(path):
        return (path / "skills/lucid-writer/SKILL.md").is_file() and (
            path / "agents/lucid-manuscript-preflight.md").is_file()

    env = os.environ.get("LUCID_WRITER")
    if env:
        return Path(env) if ready(Path(env)) else None
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
    try:
        plugins = json.loads((config / "plugins/installed_plugins.json").read_text(encoding="utf-8"))["plugins"]
        entries = [e for key, found in plugins.items() if key.split("@")[0] == "lucid-writer" for e in found]
        entries.sort(key=lambda e: (e.get("scope") == "user", str(e.get("lastUpdated", ""))), reverse=True)
        paths = [Path(e["installPath"]) for e in entries if e.get("installPath")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return next((path for path in paths if ready(path)), None)


def stale_citations(writer):
    """What lucid-writer's skills, agents and convention packs cite that this plugin does not have."""
    problems = []
    for folder in ("skills", "agents", "network", ".codex/agents"):
        for path in sorted((writer / folder).rglob("*")):
            if path.suffix not in (".md", ".toml") or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            where = path.relative_to(writer).as_posix()
            for prefix, skill in re.findall(r"[/$](lucid-lab|mycelium-extra|mycelium):([a-z][a-z0-9-]*)", text):
                if prefix != "lucid-lab" or not (ROOT / "skills" / skill / "SKILL.md").is_file():
                    problems.append("{}: {}:{}".format(where, prefix, skill))
            if ".mycelium-extra/gate.json" in text and ".lucid-lab/gate.json" not in text:
                problems.append("{}: .mycelium-extra/gate.json".format(where))
    return sorted(set(problems))


WRITER = find_lucid_writer()


def load_audit():
    spec = importlib.util.spec_from_file_location("manuscript_audit_contract", str(AUDIT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VERIFY_TESTS = ROOT / "skills/verify/tests"
sys.path[:0] = [str(VERIFY_TESTS), str(ROOT / "hooks")]
import test_verify  # noqa: E402


class Harness(test_verify.VerifyTest):
    """The verify harness (approve, run, write), without re-running its own tests."""


for _name in [name for name in dir(Harness) if name.startswith("test_")]:
    setattr(Harness, _name, None)  # inherited tests belong to test_verify.py


class ExtraSideContract(Harness):
    """What Extra writes, seen by running verify on a small fixture. No lucid-writer needed."""

    def written(self):
        self.write("analysis/a/README.md", "# A\n")
        digest = self.approve(test_verify.plan("run `{}`".format(test_verify.FIT)))
        self.run_cmd("python " + test_verify.FIT)
        self.verify("write", digest, "--analysis-dir", "analysis/a")
        return digest, os.path.join(self.root, "analysis", "a", "provenance")

    def test_write_leaves_the_files_lucid_writer_reads(self):
        digest, folder = self.written()
        names = set(os.listdir(folder))
        for name in ("verify-{}.md", "outputs-{}.tsv"):
            self.assertIn(name.format(digest), names)
        self.assertIn("PROVENANCE.md", names)
        with open(os.path.join(folder, "outputs-{}.tsv".format(digest)), encoding="utf-8") as handle:
            header = handle.readline().rstrip("\n").split("\t")
        self.assertEqual(header[:4], ["path", "written", "size", "sha256"])
        for column in ("written_by", "evidence_method", "strength"):
            self.assertIn(column, header)
        with open(os.path.join(folder, "PROVENANCE.md"), encoding="utf-8") as handle:
            index = handle.read()
        self.assertIn("| Plan | Approved | Verified | Status | Files |", index)
        self.assertRegex(index, r"\| %s \|" % digest)

    def test_the_decision_log_columns_and_new_blocks_are_pinned(self):
        """verify 0.31: lucid-writer is told the log's columns and the block names, so a rename breaks here."""
        self.assertEqual(test_verify.gate.load_verify().DECISION_COLUMNS,
                         ("ts", "phase", "decision", "why", "evidence", "result", "plan_row", "source"))
        skill = (ROOT / "skills/verify/SKILL.md").read_text(encoding="utf-8")
        for text in ("<!-- reproduce -->", "<!-- explain -->", "logs/decisions.tsv", "`unreproduced`"):
            self.assertIn(text, skill)
        installation = (ROOT / "docs/installation.md").read_text(encoding="utf-8")
        for text in ("`unreproduced` (`verify reproduce`)", "`inconclusive`", "logs/decisions.tsv"):
            self.assertIn(text, installation)

    def test_numbers_json_keys_read_from_values_computed_at(self):
        digest, _ = self.written()
        self.write("analysis/a/outputs/numbers.json", json.dumps({"namespace": "a", "values": [
            {"key": "n_gone", "value": 1, "computed_at": "code/99_gone.R:L3"}]}))
        self.assertIn("n_gone", self.verify("report", digest))

    def test_skill_documents_the_names_and_flags(self):
        skill = (ROOT / "skills/verify/SKILL.md").read_text(encoding="utf-8")
        for text in ("`verify-<hash>.md`", "`PROVENANCE.md`", "`value | file column [row]`", "<!-- claims",
                     "--claims", "--resolve-citations", "--contact"):
            self.assertIn(text, skill)
        result = subprocess.run([sys.executable, str(VERIFY), "--help"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for flag in ("--claims", "--resolve-citations", "--contact"):
            self.assertIn(flag, result.stdout)


class ManuscriptAuditStatus(unittest.TestCase):
    """The top-level status lucid-writer maps: block to Blocker, gap to cannot verify."""

    def run_audit(self, mutate):
        audit = load_audit()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("outputs", "data"):
                (root / d).mkdir()
            (root / "data/README.md").write_text("Synthetic.\n")
            (root / "outputs/freq.tsv").write_text("sample_id\tfraction\nS1\t0.25\n")
            config = {"schema": audit.SCHEMA, "data_manifest": "data/README.md",
                      "tables": [{"id": "freq", "file": "outputs/freq.tsv", "key_columns": ["sample_id"],
                                  "finite_numeric_columns": ["fraction"]}]}
            mutate(root, config)
            (root / "checks.json").write_text(json.dumps(config))
            return audit.evaluate(root, "checks.json")

    def test_pass(self):
        result = self.run_audit(lambda root, config: None)
        self.assertEqual((result["status"], result["exit_code"]), ("pass", 0))
        self.assertIsInstance(result["checks"], list)
        for check in result["checks"]:
            self.assertIn(check["status"], ("pass", "gap", "block"))

    def test_gap_when_input_missing(self):
        result = self.run_audit(lambda root, config: (root / "data/README.md").unlink())
        self.assertEqual((result["status"], result["exit_code"]), ("gap", 3))

    def test_block_when_declared_column_missing(self):
        result = self.run_audit(lambda root, config: config["tables"][0].update(required_columns=["absent"]))
        self.assertEqual((result["status"], result["exit_code"]), ("block", 2))


@unittest.skipUnless(WRITER, "lucid-writer is not installed; set LUCID_WRITER to test its side")
class LucidWriterSide(unittest.TestCase):
    """lucid-writer's own text still names what Extra writes."""

    @classmethod
    def setUpClass(cls):
        cls.skill = (WRITER / "skills/lucid-writer/SKILL.md").read_text(encoding="utf-8")
        cls.agent = (WRITER / "agents/lucid-manuscript-preflight.md").read_text(encoding="utf-8")
        cls.both = cls.skill + cls.agent

    def test_names_extra_files(self):
        for name in ("verify-<hash>.md", "outputs-<hash>.tsv", "PROVENANCE.md", "numbers.json"):
            self.assertIn(name, self.both)

    def test_names_extra_flags_that_exist(self):
        for flag in ("--claims", "--resolve-citations"):
            self.assertIn(flag, self.skill)
            self.assertIn(flag, (ROOT / "skills/verify/SKILL.md").read_text(encoding="utf-8"))

    def test_maps_audit_status_words(self):
        for word in ("block", "gap"):
            self.assertIn(word, self.agent)
        self.assertIn("verify manuscript", self.both)

    def test_cites_only_skills_that_exist(self):
        self.assertEqual(stale_citations(WRITER), [], "lucid-writer at {} cites names Lucid Lab does not have; "
                         "release a lucid-writer that uses /lucid-lab: names and reinstall it".format(WRITER))


class WriterResolution(unittest.TestCase):
    """The two helpers above, on planted copies, so they are checked without an installed lucid-writer."""

    def plant(self, root, text):
        for rel in ("skills/lucid-writer/SKILL.md", "agents/lucid-manuscript-preflight.md"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")

    def test_the_registered_copy_wins_over_a_higher_cache_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)
            registered, newer = (config / "plugins/cache/lucid-writer/lucid-writer" / v for v in ("1.4.0", "2.1.0"))
            self.plant(registered, "")
            self.plant(newer, "")
            (config / "plugins/installed_plugins.json").write_text(json.dumps({"plugins": {
                "lucid-writer@lucid-writer": [{"scope": "user", "installPath": str(registered)}]}}))
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tmp, "LUCID_WRITER": ""}):
                self.assertEqual(find_lucid_writer(), registered)

    def test_a_removed_skill_and_the_old_gate_path_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plant(Path(tmp), "/lucid-lab:verify /lucid-lab:report")
            self.assertEqual(stale_citations(Path(tmp)), [])
            self.plant(Path(tmp), "/lucid-lab:manuscript-audit /mycelium-extra:verify .mycelium-extra/gate.json")
            found = " ".join(stale_citations(Path(tmp)))
            for name in ("lucid-lab:manuscript-audit", "mycelium-extra:verify", ".mycelium-extra/gate.json"):
                self.assertIn(name, found)


if __name__ == "__main__":
    unittest.main()
