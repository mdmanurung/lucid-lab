#!/usr/bin/env python3
"""Tests for tests/bench/score_gate.py, the gate classifier benchmark.

Run: python3 tests/test_bench_gate.py
"""

import glob
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH = os.path.join(ROOT, "tests", "bench")
CORPUS = os.path.join(BENCH, "gate_corpus")
RESULTS = os.path.join(BENCH, "results")
sys.path.insert(0, BENCH)
import score_gate  # noqa: E402


def write_corpus(cases, *, directory=None, prefix="dev_", suffix=".jsonl"):
    handle = tempfile.NamedTemporaryFile(
        "w", dir=directory, prefix=prefix, suffix=suffix, delete=False, encoding="utf-8"
    )
    with handle:
        for case in cases:
            handle.write(json.dumps(case) + "\n")
    return handle.name


def run(*argv):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        score_gate.main(list(argv))
    return buffer.getvalue()


class ScorerTest(unittest.TestCase):
    def make_dev_corpus(self, cases, *, prefix="dev_"):
        tmp = tempfile.TemporaryDirectory(prefix="bench-dev-")
        self.addCleanup(tmp.cleanup)
        path = write_corpus(cases, directory=tmp.name, prefix=prefix)
        return tmp.name, path

    def test_counts_both_error_classes(self):
        dev_dir, path = self.make_dev_corpus([
            {"id": "ok", "family": "f", "command": "python analysis/a.py", "expect": ["analysis/a.py"]},
            {"id": "miss", "family": "f", "command": "cat analysis/a.py", "expect": ["analysis/a.py"]},
            {"id": "extra", "family": "g", "command": "python analysis/a.py", "expect": []},
        ])
        with mock.patch.object(score_gate, "DEV_CORPUS_DIR", dev_dir):
            report = json.loads(run(path, "--json"))[os.path.basename(path)]
        self.assertEqual((report["n"], report["false_pass"], report["false_deny"]), (3, 1, 1))
        self.assertEqual(sorted(r["id"] for r in report["failures"]), ["extra", "miss"])
        self.assertEqual(report["families"]["g"], {"n": 1, "n_run": 0, "false_pass": 0, "false_deny": 1})

    def test_each_corpus_summary_carries_schema_version_1(self):  # UD-63: inside the summary, not at the top level
        dev_dir, path = self.make_dev_corpus([
            {"id": "ok", "family": "f", "command": "python analysis/a.py", "expect": ["analysis/a.py"]},
        ])
        log = os.path.join(dev_dir, "looks.log")
        name = os.path.basename(path)
        with mock.patch.object(score_gate, "DEV_CORPUS_DIR", dev_dir):
            for extra in ((), ("--sealed", "--looks-log", log)):
                report = json.loads(run(path, "--json", *extra))
                self.assertEqual(list(report), [name], "the top-level names are the corpora (plot_gate_baseline.R)")
                self.assertEqual(report[name]["schema_version"], 1)
            text = run(path)
        self.assertNotIn("schema_version", text)
        self.assertIn("n=1 n_run=1 false_pass=0 false_deny=0 errors=0", text)

    def test_sealed_prints_no_case_text(self):
        path = write_corpus([
            {"id": "secret-id", "family": "fam-alpha", "command": "cat analysis/secret.py", "expect": ["analysis/secret.py"]},
            {"id": "other-id", "family": "fam-beta", "command": "python analysis/a.py", "expect": ["analysis/a.py"]},
        ])
        self.addCleanup(os.remove, path)
        log = path + ".looks"
        self.addCleanup(os.remove, log)
        text = run(path, "--sealed", "--looks-log", log)
        as_json = run(path, "--sealed", "--json", "--looks-log", log)
        out = text + as_json
        self.assertNotIn("secret", out)
        self.assertNotIn("fam-alpha", out)
        self.assertNotIn("fam-beta", out)
        self.assertNotIn("families", json.loads(as_json)[os.path.basename(path)])
        self.assertIn("n=2", text)
        self.assertIn("false_pass=", text)
        with open(log, encoding="utf-8") as handle:
            looks = handle.read()
        self.assertEqual(looks.count("\n"), 2)
        self.assertNotIn("secret", looks)
        self.assertIn("sealed=true", looks)

    def test_unsealed_output_keeps_family_counts(self):  # control for the sealed test
        dev_dir, path = self.make_dev_corpus([
            {"id": "a", "family": "fam-alpha", "command": "cat analysis/secret.py", "expect": ["analysis/secret.py"]},
            {"id": "b", "family": "fam-beta", "command": "python analysis/a.py", "expect": ["analysis/a.py"]},
        ])
        with mock.patch.object(score_gate, "DEV_CORPUS_DIR", dev_dir):
            out = run(path)
        self.assertIn("fam-alpha", out)
        self.assertIn("fam-beta", out)

    def test_refuses_duplicate_ids_and_missing_fields(self):
        dup = write_corpus([{"id": "a", "family": "f", "command": "ls", "expect": []}] * 2)
        bad = write_corpus([{"id": "a", "family": "f", "command": "ls"}])
        self.addCleanup(os.remove, dup)
        self.addCleanup(os.remove, bad)
        with self.assertRaises(ValueError):
            score_gate.read_cases(dup)
        with self.assertRaises(ValueError):
            score_gate.read_cases(bad)

    def test_shipped_corpora_parse(self):
        for name in ("seeds.jsonl", "mined.jsonl"):
            self.assertTrue(score_gate.read_cases(os.path.join(CORPUS, name)))

    def test_seeds_hold_the_1_0_review_cases(self):
        # UD-12: the 13 R2a cases are dev seeds; the freeze manifest of round 2 is untouched
        ids = {c["id"] for c in score_gate.read_cases(os.path.join(CORPUS, "seeds.jsonl"))}
        self.assertTrue({"r2a%02d" % i for i in range(1, 14)} <= ids)

    def test_mined_corpus_matches_the_classifier(self):
        # mined labels are today's decisions; a change here is a decision change to review, then remine
        report = json.loads(run(os.path.join(CORPUS, "mined.jsonl"), "--json"))["mined.jsonl"]
        self.assertEqual((report["failures"], report["errors"]), ([], 0), report["failures"][:5])

    def test_freeze_manifest_checksums_match(self):
        manifest = os.path.join(RESULTS, "freeze-round2.sha256")
        with open(manifest, encoding="utf-8") as handle:
            entries = [line.strip().split(None, 1) for line in handle if line.strip()]
        self.assertEqual(len(entries), 5, entries)
        for expected_hash, rel in entries:
            full = os.path.join(ROOT, rel)
            self.assertTrue(os.path.isfile(full), "missing frozen file: " + rel)
            actual = hashlib.sha256()
            with open(full, "rb") as stream:
                for chunk in iter(lambda: stream.read(65536), b""):
                    actual.update(chunk)
            self.assertEqual(actual.hexdigest(), expected_hash, "checksum mismatch for " + rel)

    def test_seeds_corpus_meets_failure_ceiling(self):
        report = json.loads(run(os.path.join(CORPUS, "seeds.jsonl"), "--json"))["seeds.jsonl"]
        self.assertEqual(report["false_deny"], 0, report["failures"])
        self.assertEqual(report["errors"], 0, report["failures"])
        self.assertLessEqual(report["false_pass"], 1, report["failures"])

    def test_no_committed_heldout_per_family_dumps(self):
        heldout_files = sorted(glob.glob(os.path.join(RESULTS, "*", "heldout.json")))
        self.assertGreaterEqual(len(heldout_files), 3)
        for path in heldout_files:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            self.assertTrue(data, path)
            for name, summary in data.items():
                self.assertNotIn("families", summary, "{}:{} leaks per-family held-out counts".format(path, name))
                self.assertNotIn("failures", summary, "{}:{} leaks held-out failure rows".format(path, name))
                self.assertEqual(summary.get("schema_version"), 1, path)
        for tsv in sorted(glob.glob(os.path.join(RESULTS, "*", "gate_by_family.tsv"))):
            with open(tsv, encoding="utf-8") as handle:
                for line in handle:
                    self.assertFalse(line.startswith("held-out\t"), tsv + " contains held-out per-family row")

    def test_heldout_path_requires_sealed_and_always_logs(self):
        self.assertFalse(score_gate._is_heldout(os.path.join(CORPUS, "seeds.jsonl")))
        self.assertFalse(score_gate._is_heldout(os.path.join(CORPUS, "mined.jsonl")))
        # 1. Path outside tests/bench/gate_corpus/ is treated as held-out and refused unsealed.
        outside = write_corpus([
            {"id": "ho-1", "family": "secret-fam", "command": "cat analysis/a.py", "expect": ["analysis/a.py"]},
        ])
        self.addCleanup(os.remove, outside)
        log = outside + ".looks"
        self.addCleanup(lambda: os.path.exists(log) and os.remove(log))
        self.assertTrue(score_gate._is_heldout(outside))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                score_gate.main([outside, "--looks-log", log])
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("refusing unsealed scoring", err.getvalue())
        with open(log, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("sealed=false", lines[0])
        self.assertNotIn("secret-fam", lines[0])

        # 2. A file naming heldout even inside dev_dir is also refused unsealed and logged.
        dev_dir, named_ho = self.make_dev_corpus(
            [{"id": "ho-2", "family": "secret-fam", "command": "python analysis/a.py", "expect": ["analysis/a.py"]}],
            prefix="gate_heldout_",
        )
        with mock.patch.object(score_gate, "DEV_CORPUS_DIR", dev_dir):
            self.assertTrue(score_gate._is_heldout(named_ho))
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx2:
                    score_gate.main([named_ho, "--looks-log", log])
            self.assertEqual(ctx2.exception.code, 2)

        # 3. With --sealed, held-out scoring succeeds totals-only and logs sealed=true.
        sealed_json = run(outside, "--sealed", "--json", "--looks-log", log)
        parsed = json.loads(sealed_json)[os.path.basename(outside)]
        self.assertEqual(parsed["n"], 1)
        self.assertNotIn("families", parsed)
        self.assertNotIn("failures", parsed)
        with open(log, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("sealed=true", lines[-1])


if __name__ == "__main__":
    unittest.main()
