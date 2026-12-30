"""Unit tests for `hooks/sbatch_wrap.py` and `ll sbatch` CLI integration.

Run: python3.12 -m unittest hooks/tests/test_sbatch_wrap.py
"""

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
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
LL = os.path.join(HOOKS, "ll")

if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
if os.path.join(REPO, "skills", "verify", "scripts") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "skills", "verify", "scripts"))

import sbatch_wrap  # noqa: E402
import verify  # noqa: E402


class ArraySpecTests(unittest.TestCase):
    def test_expand_ranges_steps_lists_and_throttle(self):
        self.assertEqual(sbatch_wrap.expand_array_spec("1-4"), [1, 2, 3, 4])
        self.assertEqual(sbatch_wrap.expand_array_spec("0-6:2"), [0, 2, 4, 6])
        self.assertEqual(sbatch_wrap.expand_array_spec("1,3,5"), [1, 3, 5])
        self.assertEqual(sbatch_wrap.expand_array_spec("1-3,7-8%2"), [1, 2, 3, 7, 8])

    def test_invalid_specs_raise(self):
        for bad in ("", "5-2", "1-4:0", "abc", "-1"):
            with self.assertRaises(ValueError, msg=bad):
                sbatch_wrap.expand_array_spec(bad)


class SbatchWrapUnitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        os.makedirs(os.path.join(self.root, "analysis", "demo", "code"))
        for name in ("step1.sh", "step2.sh", "array_job.sh"):
            with open(os.path.join(self.root, "analysis", "demo", "code", name), "w", encoding="utf-8") as fh:
                fh.write("#!/bin/bash\necho {}\n".format(name))

    def test_loop_targets_produce_per_step_receipts_and_sacct_links(self):
        job_counter = [1000]

        def fake_runner(argv, cwd):
            if argv[0] == "sbatch":
                job_counter[0] += 1
                return 0, "Submitted batch job {}\n".format(job_counter[0]), ""
            if argv[0] == "sacct":
                return 0, "1001|COMPLETED|0:0|2026-12-26T01:00:00|2026-12-26T01:05:00\n1002|FAILED|1:0|2026-12-26T01:00:00|2026-12-26T01:02:00\n", ""
            raise AssertionError("unexpected command: {}".format(argv))

        steps = sbatch_wrap.expand_steps(
            targets=["analysis/demo/code/step1.sh", "analysis/demo/code/step2.sh"],
            sbatch_args=["--mem=4G"],
        )
        res = sbatch_wrap.submit_steps(
            self.root, steps, plan_hash="abcd1234", session_id="s1",
            poll_sacct=True, runner=fake_runner,
        )
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["job_ids"], ["1001", "1002"])
        self.assertEqual(len(res["receipts"]), 2)
        r1, r2 = res["receipts"]
        self.assertEqual(r1["schema"], "lucid-lab.receipt.v1")
        self.assertEqual(r1["job_id"], "1001")
        self.assertEqual(r1["sacct_state"], "COMPLETED")
        self.assertEqual(r1["plans"], ["abcd1234"])
        self.assertIn("sha256", r1["script"])
        self.assertEqual(r2["job_id"], "1002")
        self.assertEqual(r2["sacct_state"], "FAILED")
        self.assertEqual(r2["sacct_exit_code"], "1:0")

        # Written receipts are valid for verify.read_jsonl
        invalid = []
        loaded = verify.read_jsonl(res["receipts_path"], invalid)
        self.assertEqual(invalid, [])
        self.assertEqual(len(loaded), 2)

    def test_array_submission_expands_into_per_task_receipts_with_exit_conflict(self):
        def fake_runner(argv, cwd):
            if argv[0] == "sbatch":
                return 0, "Submitted batch job 2000\n", ""
            if argv[0] == "sacct":
                return 0, (
                    "2000_1|COMPLETED|0:0|2026-12-26T01:00:00|2026-12-26T01:01:00\n"
                    "2000_2|COMPLETED|1:0|2026-12-26T01:00:00|2026-12-26T01:01:00\n"
                    "2000_3|TIMEOUT|0:15|2026-12-26T01:00:00|2026-12-26T02:00:00\n"
                ), ""
            raise AssertionError("unexpected command: {}".format(argv))

        steps = sbatch_wrap.expand_steps(
            array_spec="1-3",
            sbatch_args=["analysis/demo/code/array_job.sh"],
        )
        res = sbatch_wrap.submit_steps(
            self.root, steps, plan_hash="deadbeef", session_id="s2",
            poll_sacct=True, runner=fake_runner,
        )
        self.assertEqual(res["job_ids"], ["2000_1", "2000_2", "2000_3"])
        by_job = {r["job_id"]: r for r in res["receipts"]}
        self.assertEqual(by_job["2000_1"]["sacct_state"], "COMPLETED")
        self.assertEqual(by_job["2000_2"]["sacct_state"], sbatch_wrap.EXIT_CONFLICT)
        self.assertEqual(by_job["2000_3"]["sacct_state"], "TIMEOUT")
        self.assertEqual(by_job["2000_2"]["array_parent_job_id"], "2000")
        self.assertEqual(by_job["2000_2"]["array_task_id"], "2")

    def test_items_template_and_dry_run(self):
        called = []

        def fail_if_called(argv, cwd):
            called.append(argv)
            return 0, "", ""

        steps = sbatch_wrap.expand_steps(
            items=["donorA", "donorB"],
            sbatch_args=["analysis/demo/code/step1.sh", "--donor", "{item}"],
        )
        res = sbatch_wrap.submit_steps(self.root, steps, dry_run=True, runner=fail_if_called)
        self.assertEqual(called, [])
        self.assertIsNone(res["receipts_path"])
        self.assertEqual(len(res["receipts"]), 2)
        self.assertIn("--donor donorA", res["receipts"][0]["command"])
        self.assertIn("--donor donorB", res["receipts"][1]["command"])

    def test_cli_ll_sbatch_and_verify_sacct_state_per_array_task(self):
        bin_dir = tempfile.TemporaryDirectory()
        self.addCleanup(bin_dir.cleanup)
        mock_sbatch = os.path.join(bin_dir.name, "mock_sbatch.py")
        mock_sacct = os.path.join(bin_dir.name, "mock_sacct.py")
        with open(mock_sbatch, "w", encoding="utf-8") as fh:
            fh.write("#!/usr/bin/env python3.12\nprint('Submitted batch job 7777')\n")
        with open(mock_sacct, "w", encoding="utf-8") as fh:
            fh.write(
                "#!/usr/bin/env python3.12\n"
                "print('7777_1|COMPLETED|0:0|2026-12-26T01:00:00|2026-12-26T01:05:00')\n"
                "print('7777_2|FAILED|1:0|2026-12-26T01:00:00|2026-12-26T01:02:00')\n"
            )
        for p in (mock_sbatch, mock_sacct):
            os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)

        proc = subprocess.run(
            [LL, "sbatch", "--repo", self.root, "--plan", "abcd1234", "--array", "1-2",
             "--sbatch", mock_sbatch, "--sacct", mock_sacct, "--poll", "--json",
             "--", "analysis/demo/code/array_job.sh"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["job_ids"], ["7777_1", "7777_2"])
        self.assertEqual(data["sacct"]["7777_1"]["state"], "COMPLETED")
        self.assertEqual(data["sacct"]["7777_2"]["state"], "FAILED")

        # Also check `ll sbatch status` subcommand
        st_proc = subprocess.run(
            [LL, "sbatch", "status", "7777_1", "7777_2", "--sacct", mock_sacct, "--json"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(st_proc.returncode, 0, st_proc.stderr)
        st_data = json.loads(st_proc.stdout)
        self.assertEqual(st_data["7777_1"]["state"], "COMPLETED")
        self.assertEqual(st_data["7777_2"]["state"], "FAILED")

        # verify.sacct_state resolves per-task IDs independently without cross-matching
        self.assertEqual(verify.sacct_state(mock_sacct, "7777_1", time.time())["state"], "COMPLETED")
        self.assertEqual(verify.sacct_state(mock_sacct, "7777_2", time.time())["state"], "FAILED")


if __name__ == "__main__":
    unittest.main()
