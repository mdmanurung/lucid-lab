"""Run: python3.12 skills/data-contract-check/tests/test_dispatch.py

One checker, two paths. A project's `.mycelium/plugin-root` no longer picks a checker, and the
core path is a shim that runs the implementation by path or from stdin.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "data_contract_check.py")
SHIM = os.path.join(HERE, "..", "..", "core", "scripts", "data_contract_check.py")
FIXTURES = os.path.join(HERE, "fixtures")
CONTRACT = {"schema": "lucid-lab.data_contract.v1", "table": "samples.tsv",
            "checks": [{"kind": "schema", "columns": ["sample"]}]}


class OnePathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.contract = os.path.join(self.tmp.name, "contract.json")
        with open(self.contract, "w") as handle:
            json.dump(CONTRACT, handle)

    def run_checker(self, script, stdin):
        args = ["--contract", self.contract, "--root", FIXTURES]
        source = open(script) if stdin else None
        try:
            return subprocess.run([sys.executable, "-" if stdin else script] + args, stdin=source,
                                  cwd=self.tmp.name, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)
        finally:
            if source:
                source.close()

    def test_a_plugin_pointer_no_longer_picks_another_checker(self):
        plugin = os.path.join(self.tmp.name, "plugin")
        os.makedirs(os.path.join(plugin, ".claude-plugin"))
        os.makedirs(os.path.join(plugin, "skills", "core", "scripts"))
        with open(os.path.join(plugin, ".claude-plugin", "plugin.json"), "w") as handle:
            json.dump({"name": "lucid-lab", "version": "1.0.0"}, handle)
        with open(os.path.join(plugin, "skills", "core", "scripts", "data_contract_check.py"), "w") as handle:
            handle.write("print('STUB')\n")
        os.makedirs(os.path.join(self.tmp.name, ".mycelium"))
        with open(os.path.join(self.tmp.name, ".mycelium", "plugin-root"), "w") as handle:
            handle.write(plugin + "\n")
        proc = self.run_checker(SCRIPT, True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("STUB", proc.stdout)
        self.assertIn("PASS", proc.stdout)

    def test_both_paths_give_the_same_report(self):
        expected = self.run_checker(SCRIPT, False)
        self.assertEqual(expected.returncode, 0, expected.stderr)
        for script, stdin in ((SCRIPT, True), (SHIM, False), (SHIM, True)):
            proc = self.run_checker(script, stdin)
            if stdin and script == SHIM and not os.path.exists("/proc/self/fd/0"):
                continue  # without /proc the shim needs a plugin-root variable
            self.assertEqual((proc.returncode, proc.stdout), (0, expected.stdout), proc.stderr)


if __name__ == "__main__":
    unittest.main()
