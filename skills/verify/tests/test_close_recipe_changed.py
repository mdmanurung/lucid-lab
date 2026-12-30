"""Unit tests for Tier A3 (`ll verify close`), Tier B5 (`validation_recipe.md` L1-L4 + `--strict-layers`),
and Tier B3 (`--changed-only` scilintr).

Run: python3.12 -m unittest skills/verify/tests/test_close_recipe_changed.py
"""

import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
VERIFY_PY = os.path.join(REPO, "skills", "verify", "scripts", "verify.py")
LL = os.path.join(REPO, "hooks", "ll")

sys.path.insert(0, os.path.join(REPO, "skills", "verify", "scripts"))
import verify  # noqa: E402


def _sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def _make_mock_scilintr(folder):
    """Create a tiny mock scilintr executable that flags any Python file containing `# LINT_FAIL`."""
    script = os.path.join(folder, "mock_scilintr.py")
    with open(script, "w", encoding="utf-8") as handle:
        handle.write(
            "#!{}\n".format(sys.executable)
            + "import sys\n"
            "found = False\n"
            "for p in sys.argv[1:]:\n"
            "    if p.startswith('-'): continue\n"
            "    try:\n"
            "        lines = open(p, encoding='utf-8').read().splitlines()\n"
            "    except OSError:\n"
            "        continue\n"
            "    for idx, line in enumerate(lines, 1):\n"
            "        if 'LINT_FAIL' in line:\n"
            "            print(f'{p}:{idx}:1: [mock-rule] flagged lint debt')\n"
            "            found = True\n"
            "sys.exit(1 if found else 0)\n"
        )
    os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
    return script


class VerifyFeaturesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.tools = tempfile.TemporaryDirectory()
        self.addCleanup(self.tools.cleanup)
        self.mock_scilintr = _make_mock_scilintr(self.tools.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=self.root, check=True)
        os.makedirs(os.path.join(self.root, ".lucid-lab", "approvals"), exist_ok=True)
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        self.analysis = os.path.join(self.root, "analysis", "demo")
        os.makedirs(os.path.join(self.analysis, "code"), exist_ok=True)
        os.makedirs(os.path.join(self.analysis, "outputs"), exist_ok=True)
        os.makedirs(os.path.join(self.analysis, "plans"), exist_ok=True)
        os.makedirs(os.path.join(self.analysis, "logs"), exist_ok=True)
        with open(os.path.join(self.analysis, "logs", "decisions.tsv"), "w", encoding="utf-8") as fh:
            fh.write("ts\tphase\tdecision\twhy\tevidence\tresult\tplan_row\tsource\n")
        with open(os.path.join(self.analysis, "DEMO.md"), "w", encoding="utf-8") as fh:
            fh.write("# Demo\n\n## Outputs\n\n| Output | Notes |\n|---|---|\n")

    def _write_file(self, rel, content):
        full = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
        return full

    def _git_commit(self, msg="commit"):
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", msg], cwd=self.root, check=True)

    def _setup_approved_run(self, digest="abcd1234", script_rel="analysis/demo/code/01_run.py",
                            script_body="import random\nrandom.seed(42)\nprint('ok')\n",
                            output_rel="analysis/demo/outputs/res.tsv",
                            output_body="gene\tval\nMX1\t2.5\n",
                            extra_claims=False, extra_test_receipt=False):
        script_full = self._write_file(script_rel, script_body)
        if extra_claims:
            self._write_file(
                "analysis/demo/DEMO.md",
                "# Demo\n\nMX1 is 2.5.\n\n<!-- claims\n2.5 | analysis/demo/outputs/res.tsv val MX1\n-->\n\n"
                "## Outputs\n\n| Output | Notes |\n|---|---|\n",
            )
        self._git_commit("initial")

        plan_text = (
            "**Objective.** Test verification\n\n"
            "Outputs: {}\n\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | `{}` | seed 42 | user | check output |\n\n"
            "Plan status: READY\n"
        ).format(output_rel, script_rel)
        plan_hash = hashlib.sha256(plan_text.encode("utf-8")).hexdigest()[:8]
        digest = plan_hash
        approved_at = time.time() - 10
        approval = {
            "hash": digest,
            "plan": plan_text,
            "approved_at": approved_at,
            "session_id": "s1",
            "pins": {},
            "schema_version": 1,
        }
        with open(os.path.join(self.root, ".lucid-lab", "approvals", digest + ".json"), "w", encoding="utf-8") as fh:
            json.dump(approval, fh)

        out_full = self._write_file(output_rel, output_body)
        now = time.time()
        st = os.stat(script_full)
        ost = os.stat(out_full)
        receipt = {
            "schema": "lucid-lab.receipt.v1",
            "ts": now,
            "started": now - 1,
            "session_id": "s1",
            "cwd": ".",
            "command": "python3 {}".format(script_rel),
            "kind": "python3",
            "paths": [script_rel],
            "explore": False,
            "plans": [digest],
            "pins": {},
            "pins_checked": True,
            "launch_match": "matched",
            "attempt_id": "att0000000000001",
            "exit_status": 0,
            "script": {"path": script_rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                       "sha256": _sha256(script_full), "git": "clean"},
            "outputs_observation": "observed",
            "outputs_changed": {"created": [output_rel], "changed": []},
            "outputs_after": {output_rel: [ost.st_size, ost.st_mtime_ns]},
            "command_env": {"CONDA_DEFAULT_ENV": "test-env"},
        }
        lines = [json.dumps(receipt)]
        if extra_test_receipt:
            lines.append(json.dumps({
                "schema": "lucid-lab.receipt.v1",
                "ts": now + 0.1,
                "started": now,
                "session_id": "s1",
                "cwd": ".",
                "command": "pytest analysis/demo/tests",
                "kind": "pytest",
                "paths": [],
                "explore": False,
                "plans": [digest],
                "launch_match": "matched",
                "attempt_id": "att0000000000002",
                "exit_status": 0,
            }))
        with open(os.path.join(self.root, ".lucid-lab", "receipts.jsonl"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        return digest

    def _run_verify(self, *args):
        return subprocess.run(
            [sys.executable, VERIFY_PY, "--plugin-root", REPO, "--repo", self.root,
             "--scilintr", self.mock_scilintr, *args],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        )

    # ---------------- Tier A3: `ll verify close <hash>` ----------------

    def test_close_requires_yes_non_interactively_and_prints_three_checks(self):
        digest = self._setup_approved_run(extra_claims=True)
        res = self._run_verify("close", digest)
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("## Changed-script diff summary", res.stdout)
        self.assertIn("1. Plan-hash & receipts:", res.stdout)
        self.assertIn("2. Number-to-file claims:", res.stdout)
        self.assertIn("1 verified", res.stdout)
        self.assertIn("3. Environment & seed provenance:", res.stdout)
        self.assertIn("random.seed", res.stdout)
        self.assertIn("pass --yes", res.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.analysis, "provenance", "PROVENANCE.md")))

    def test_close_yes_writes_provenance_bundle_in_one_turn(self):
        digest = self._setup_approved_run(extra_claims=True)
        res = self._run_verify("close", digest, "--yes")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Verify status: CONFORMS", res.stdout)
        self.assertIn("wrote analysis/demo/provenance/PROVENANCE.md", res.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.analysis, "provenance", "verify-{}.md".format(digest))))
        self.assertTrue(os.path.isfile(os.path.join(self.analysis, "provenance", "evidence-{}.json".format(digest))))

    def test_close_via_ll_cli_json(self):
        digest = self._setup_approved_run(extra_claims=True)
        proc = subprocess.run(
            [LL, "verify", "close", digest, "--repo", self.root, "--scilintr", self.mock_scilintr, "--yes", "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["closed"])
        self.assertEqual(payload["hash"], digest)
        self.assertEqual(payload["status"], "CONFORMS")
        self.assertTrue(any(p.endswith("PROVENANCE.md") for p in payload["written"]))

    # ---------------- Tier B5: `validation_recipe.md` L1-L4 + `--strict-layers` ----------------

    def test_validation_recipe_autofills_l1_and_does_not_block_conforms_by_default(self):
        digest = self._setup_approved_run(extra_claims=True, extra_test_receipt=True)
        self._write_file(
            "analysis/demo/plans/validation_recipe.md",
            "# Validation Recipe\n\n"
            "## Pre-Specified Claims & Acceptance Criteria\n\n"
            "| Claim ID | Claim | Provenance | Required Layers |\n"
            "|---|---|---|---|\n"
            "| `C1` | MX1 upregulated | `user` | `L1, L2` |\n\n"
            "## Layer 1: Implementation Verification\n\n"
            "| Check ID | Check Description | Command | Pass Criterion | Receipt ID | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L1.1` | Receipt match | verify | exit 0 | `<receipt-id>` | `gap` |\n"
            "| `L1.3` | Unit tests | pytest | pass | `<receipt-id>` | `gap` |\n"
            "| `L1.4` | Deterministic numbers | check | match | `<receipt-id>` | `gap` |\n\n"
            "## Layer 2: Biological Validation\n\n"
            "| Check ID | Validation Type | Concrete Test | Provenance | Receipt ID / Hand-Check | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L2.1` | Positive control | canonical markers | `user` | `<receipt-id / hand-check>` | `gap` |\n"
            "| `L2.2` | Negative control | permuted labels | `user` | `<receipt-id / hand-check>` | `pass` |\n",
        )
        res = self._run_verify("report", digest, "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["status"], "CONFORMS")
        vr = data["validation_recipe"]
        self.assertIsNotNone(vr)
        by_id = {r["id"]: r for r in vr["rows"]}
        self.assertEqual(by_id["L1.1"]["status"], "pass")
        self.assertTrue(by_id["L1.1"]["auto_filled"])
        self.assertEqual(by_id["L1.3"]["status"], "pass")
        self.assertTrue(by_id["L1.3"]["auto_filled"])
        self.assertEqual(by_id["L1.4"]["status"], "pass")
        self.assertTrue(by_id["L1.4"]["auto_filled"])
        # L2.2 claimed pass with a placeholder receipt -> unbacked
        self.assertEqual(vr["summary"]["L2"]["unbacked"], 1)
        self.assertEqual(vr["summary"]["L2"]["gap"], 1)

        # Text report includes the L1-L4 section and stays CONFORMS
        txt = self._run_verify("report", digest)
        self.assertEqual(txt.returncode, 0, txt.stderr)
        self.assertIn("## Validation recipe (L1-L4)", txt.stdout)
        self.assertIn("Verify status: CONFORMS", txt.stdout)

    def test_validation_recipe_strict_layers_blocks_missing_or_unbacked_l2_l4(self):
        digest = self._setup_approved_run(extra_claims=True)
        self._write_file(
            "analysis/demo/validation_recipe.md",
            "# Validation Recipe\n\n"
            "## Pre-Specified Claims & Acceptance Criteria\n\n"
            "| Claim ID | Claim | Provenance | Required Layers |\n"
            "|---|---|---|---|\n"
            "| `C1` | Primary claim | `user` | `L1, L2` |\n\n"
            "## Layer 1\n\n"
            "| Check ID | Desc | Cmd | Crit | Receipt ID | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L1.1` | Receipt match | verify | exit 0 | `<receipt-id>` | `gap` |\n\n"
            "## Layer 2\n\n"
            "| Check ID | Type | Test | Prov | Receipt ID / Hand-Check | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L2.1` | Positive control | markers | `user` | `<receipt-id / hand-check>` | `gap` |\n"
            "| `L2.2` | Negative control | null | `user` | `<receipt-id>` | `pass` |\n\n"
            "## Layer 3\n\n"
            "| Check ID | Axis | Sweep | Crit | Receipt ID | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L3.1` | Sweep | +/-20% | stable | `<receipt-id>` | `gap` |\n",
        )
        strict = self._run_verify("report", digest, "--strict-layers", "--json")
        self.assertEqual(strict.returncode, 0, strict.stderr)
        data = json.loads(strict.stdout)
        self.assertEqual(data["status"], "DOES_NOT_CONFORM")
        blocks = [msg for lvl, msg in data["findings"] if lvl == "block"]
        self.assertTrue(any("L2.1" in b for b in blocks))
        self.assertTrue(any("L2.2" in b and "without a receipt" in b for b in blocks))
        # L3 is NOT in Required Layers (only L1, L2), so L3.1 should not block
        self.assertFalse(any("L3.1" in b for b in blocks))

        # Now back both L2.1 and L2.2 with explicit receipt / hand-check and mark pass -> CONFORMS
        self._write_file(
            "analysis/demo/validation_recipe.md",
            "# Validation Recipe\n\n"
            "## Pre-Specified Claims & Acceptance Criteria\n\n"
            "| Claim ID | Claim | Provenance | Required Layers |\n"
            "|---|---|---|---|\n"
            "| `C1` | Primary claim | `user` | `L1, L2` |\n\n"
            "## Layer 1\n\n"
            "| Check ID | Desc | Cmd | Crit | Receipt ID | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L1.1` | Receipt match | verify | exit 0 | `<receipt-id>` | `gap` |\n\n"
            "## Layer 2\n\n"
            "| Check ID | Type | Test | Prov | Receipt ID / Hand-Check | Status |\n"
            "|---|---|---|---|---|---|\n"
            "| `L2.1` | Positive control | markers | `user` | `hand-check:user-2026-12-26` | `pass` |\n"
            "| `L2.2` | Negative control | null | `user` | `att0000000000009` | `pass` |\n",
        )
        strict_ok = self._run_verify("report", digest, "--strict-layers", "--json")
        self.assertEqual(strict_ok.returncode, 0, strict_ok.stderr)
        self.assertEqual(json.loads(strict_ok.stdout)["status"], "CONFORMS")

    # ---------------- Tier B3: `--changed-only` scilintr ----------------

    def test_changed_only_skips_preexisting_lint_debt_but_catches_modified_file(self):
        # Commit pre-existing lint debt before approval
        self._write_file("analysis/demo/code/00_legacy_debt.py", "# LINT_FAIL old debt\nx = 1\n")
        digest = self._setup_approved_run()

        # Without --changed-only, legacy debt blocks CONFORMS
        full_res = self._run_verify("report", digest, "--json")
        self.assertEqual(full_res.returncode, 0, full_res.stderr)
        full_data = json.loads(full_res.stdout)
        self.assertEqual(full_data["status"], "DOES_NOT_CONFORM")
        self.assertEqual(len(full_data["lint"]["findings"]), 1)

        # With --changed-only and no modified files, legacy debt is skipped -> CONFORMS
        co_res = self._run_verify("report", digest, "--changed-only", "--json")
        self.assertEqual(co_res.returncode, 0, co_res.stderr)
        co_data = json.loads(co_res.stdout)
        self.assertEqual(co_data["status"], "CONFORMS")
        self.assertTrue(co_data["lint"]["changed_only"])
        self.assertEqual(co_data["lint"]["skipped_unmodified"], 2)
        self.assertEqual(co_data["lint"]["findings"], [])

        # Adding a new untracked file with a lint issue still blocks under --changed-only
        self._write_file("analysis/demo/code/02_new_bad.py", "# LINT_FAIL new issue\ny = 2\n")
        co_bad = self._run_verify("report", digest, "--changed-only", "--json")
        self.assertEqual(co_bad.returncode, 0, co_bad.stderr)
        co_bad_data = json.loads(co_bad.stdout)
        self.assertEqual(co_bad_data["status"], "DOES_NOT_CONFORM")
        self.assertEqual(len(co_bad_data["lint"]["findings"]), 1)
        self.assertIn("02_new_bad.py", co_bad_data["lint"]["findings"][0][0])


if __name__ == "__main__":
    unittest.main()
