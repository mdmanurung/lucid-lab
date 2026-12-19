"""Which command forms open Mycelium's post-action cycle.

Mycelium's PostToolUse hook asks its detector (`extract_data_lineage_event.py
--check-post-action`) whether a Bash command ran an analysis. Exit 0 means the
cycle opens. This test asks the real detector about each form Extra uses or
could use, so a change in Mycelium shows up here.

The detector is the bundled copy under skills/core/; MYCELIUM_UPSTREAM names another one.
"""
import glob
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
RELATIVE = "skills/core/scripts/extract_data_lineage_event.py"


def find_detector():
    root = os.environ.get("MYCELIUM_UPSTREAM") or Path(__file__).resolve().parents[1]
    return Path(root) / RELATIVE


DETECTOR = find_detector()


class PostActionDetector(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DETECTOR.is_file(), DETECTOR)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        (self.project / "script.py").write_text("print(1)\n")
        (self.project / "run.sh").write_text("#!/bin/sh\npython script.py\n")
        (self.project / "Snakefile").write_text("rule all:\n    input: []\n")
        (self.project / "job.sbatch").write_text("#!/bin/sh\npython script.py\n")

    def opens_cycle(self, command):
        result = subprocess.run(
            [sys.executable, str(DETECTOR), "--cwd", str(self.project), "--ts", "2026-01-01T00:00:00Z",
             "--bash-cmd", command, "--bash-exit", "0", "--check-post-action"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return result.returncode == 0

    def test_old_sh_py_sh_form_opens_the_cycle_and_llpy_does_not(self):
        # VERDICT 2026-11-13, Mycelium 0.9.3: the detector reads `sh <file>.sh` as a shell runner, so the old
        # helper form `sh .../hooks/py.sh` opens the cycle. Extra's skills now call the extensionless
        # `hooks/llpy`, which the detector ignores. py.sh stays for hooks, which are not agent Bash calls.
        py_sh = self.project / "py.sh"
        py_sh.write_text("#!/bin/sh\nexec python \"$@\"\n")
        skill = ROOT / "skills/verify"
        for command in (
            "sh {} - --plugin-root {} status < {}/scripts/verify.py".format(py_sh, ROOT, skill),
            "sh {} script.py status".format(py_sh),
        ):
            with self.subTest(command=command):
                self.assertTrue(self.opens_cycle(command))
        for command in (
            "{}/../../hooks/llpy - --plugin-root {}/../.. status < {}/scripts/verify.py".format(skill, skill, skill),
            "{}/hooks/llpy - status < script.py".format(ROOT),
            "{}/hooks/llpy script.py status".format(ROOT),
        ):
            with self.subTest(command=command):
                self.assertFalse(self.opens_cycle(command))

    def test_forms_that_open_the_cycle(self):
        for command in ("bash run.sh", "snakemake -j1", "sbatch job.sbatch", "python script.py"):
            with self.subTest(command=command):
                self.assertTrue(self.opens_cycle(command))

    def test_extensionless_launcher_does_not_open_the_cycle(self):
        # A real extensionless executable: no .sh suffix, not an interpreter word, so the detector ignores it.
        launcher = self.project / "llpy"
        launcher.write_text("#!/bin/sh\nexec python \"$@\"\n")
        launcher.chmod(0o755)
        for command in ("{}/llpy - status < script.py".format(self.project), "./llpy script.py status",
                        "llpy script.py status"):
            with self.subTest(command=command):
                self.assertFalse(self.opens_cycle(command))

    def test_non_executing_forms_do_not_open_the_cycle(self):
        for command in ("snakemake -n", "bash -n run.sh", "sbatch --help"):
            with self.subTest(command=command):
                self.assertFalse(self.opens_cycle(command))


if __name__ == "__main__":
    unittest.main()
