"""Run: python3 skills/decision-status/tests/test_decision_threads.py"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "decision_threads.py")
LIVING = os.path.join(HERE, "fixtures", ".living")


def run(*args):
    with open(SCRIPT) as source:
        out = subprocess.check_output(
            [sys.executable, "-", "--living-dir", LIVING, "--json"] + list(args),
            stdin=source)
    return json.loads(out.decode("utf-8"))


class DecisionThreadsTest(unittest.TestCase):
    def test_counts_headings_outside_fences(self):
        titles = [e["title"] for e in run()]
        self.assertEqual(len(titles), 6)
        self.assertNotIn("Not an entry inside a fence", titles)

    def test_template_status_is_ignored(self):
        fmt = [e for e in run() if e["title"] == "Format"][0]
        self.assertNotIn("status", fmt)

    def test_sorted_by_date_not_file_order(self):
        lines = [e["line"] for e in run("--tag", "method-selection")]
        self.assertEqual(lines, [17, 11, 32])

    def test_heading_formats(self):
        by_line = {e["line"]: e for e in run()}
        self.assertEqual(by_line[17]["date"], "2026-03-01")
        self.assertEqual(by_line[17]["title"], "Method A confirmed as production correction")
        self.assertEqual(by_line[17]["positional_ids"], ["D-007"])
        self.assertEqual(by_line[24]["date"], "2026-03-05")
        self.assertIsNone(by_line[28]["date"])

    def test_raw_fields_and_hints(self):
        by_line = {e["line"]: e for e in run()}
        self.assertEqual(by_line[17]["status"], "active (supersedes the [2026-02-01 revisit] note)")
        self.assertEqual(by_line[11]["hints"], ["held"])
        self.assertEqual(by_line[17]["hints"], ["confirmed"])
        self.assertNotIn("status", by_line[11])
        self.assertEqual(by_line[32]["resolved_by"], "user, 2026-04-01")

    def test_colon_inside_bold_field(self):
        by_line = {e["line"]: e for e in run()}
        self.assertEqual(by_line[11]["tags"], ["method-selection", "method-b"])

    def test_ascii_locale_prints_non_ascii(self):
        # Python 3.6 under LC_ALL=C writes ASCII to stdout; 3.7+ does so once locale coercion is off.
        living = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, living)
        with open(os.path.join(living, "decisions.md"), "w", encoding="utf-8") as handle:
            handle.write("# Decisions\n\n## 2026-10-01 Use BH, α = 0.05\n\n**Status:** active\n")
        env = dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0")
        with open(SCRIPT, "rb") as source:
            out = subprocess.check_output([sys.executable, "-", "--living-dir", living], stdin=source, env=env)
        self.assertIn(b"BH, \\u03b1 = 0.05", out)

    def test_term_searches_body_of_untagged_entries(self):
        lines = [e["line"] for e in run("--term", "method-b")]
        self.assertIn(24, lines)

    def test_invalid_search_regex_is_a_usage_error(self):
        with open(SCRIPT) as source:
            proc = subprocess.run([sys.executable, "-", "--living-dir", LIVING, "--term", "["],
                                  stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("invalid --term regex", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_nested_fence_markers_do_not_create_decision_entries(self):
        living = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, living)
        with open(os.path.join(living, "decisions.md"), "w", encoding="utf-8") as handle:
            handle.write("## 2026-10-01 Actual decision\n\n````markdown\n```\n"
                         "## 2026-10-02 Example, not a decision\n~~~\n"
                         "## 2026-10-03 Also an example\n````\n"
                         "## 2026-10-04 Another actual decision\n")
        entries = run("--living-dir", living)
        self.assertEqual([entry["title"] for entry in entries],
                         ["Actual decision", "Another actual decision"])


    def test_bom_keeps_first_entry_and_unclosed_fence_is_a_stated_gap(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "decisions.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("\ufeff### [2026-01-01] Use method A\n\n### [2026-02-01] B\n```\n"
                             "### [2026-03-01] Hidden\n")
            with open(SCRIPT) as source:
                proc = subprocess.run([sys.executable, "-", "--living-dir", root, "--json"],
                                      stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual([e["title"] for e in json.loads(proc.stdout.decode())], ["Use method A", "B"])
            self.assertIn("ends inside a code fence opened at line 4", proc.stderr.decode())

    def test_decisions_tsv_extracts_drift_improvised_explore_without_living_dir(self):
        with tempfile.TemporaryDirectory() as root:
            absent_living = os.path.join(root, ".living")
            tsv_a = os.path.join(root, "a_decisions.tsv")
            tsv_b = os.path.join(root, "b_decisions.tsv")
            header = "ts\tphase\tdecision\twhy\tevidence\tresult\tplan_row\tsource\n"
            with open(tsv_a, "w", encoding="utf-8") as handle:
                handle.write(
                    header
                    + "2026-04-01T08:00:00Z\tstart\t\t\t\t\t\t\n"
                    + "2026-04-01T08:05:00Z\tfit\tPlanned choice\tper plan\tcode/01.R\tok\t1\tuser\n"
                    + "2026-04-03T10:00:00Z\tfit\tSwitch optimizer\t[drift from D-002] stalled\tlogs/fit.log\tconverged\t2\tdrift:recovery\n"
                    + "2026-04-02T09:00:00Z\tpilot\tTry alt cutoff\tpilot test\tfigure:pilot.png\t0.82\texplore:ep-9\texplore-pilot\n"
                )
            with open(tsv_b, "w", encoding="utf-8") as handle:
                handle.write(
                    header
                    + "2026-04-04T11:00:00Z\tqc\tDrop batch 3\truntime recovery\tqc.tsv\tclean\t3\timprovised:recovery\n"
                    + "2026-04-05T12:00:00Z\tfit\tCombined detour\t[drift from D-005] fallback\tfit2.log\tok\tdrift\tdrift:improvised:recovery\n"
                )
            with open(SCRIPT) as source:
                proc = subprocess.run(
                    [sys.executable, "-", "--living-dir", absent_living,
                     "--decisions-tsv", tsv_a, "--decisions-tsv", tsv_b, "--json"],
                    stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            entries = json.loads(proc.stdout)
            self.assertEqual([e["title"] for e in entries],
                             ["Try alt cutoff", "Switch optimizer", "Drop batch 3", "Combined detour"])
            self.assertEqual([e["date"] for e in entries],
                             ["2026-04-02", "2026-04-03", "2026-04-04", "2026-04-05"])
            self.assertEqual(entries[0]["tags"], ["explore"])
            self.assertEqual(entries[1]["tags"], ["drift"])
            self.assertEqual(entries[1]["positional_ids"], ["D-002"])
            self.assertEqual(entries[2]["tags"], ["improvised"])
            self.assertEqual(entries[3]["tags"], ["drift", "improvised"])
            self.assertEqual(entries[0]["plan_row"], "explore:ep-9")
            # Tag and term filters work on TSV rows too
            with open(SCRIPT) as source:
                filtered = subprocess.check_output(
                    [sys.executable, "-", "--living-dir", absent_living,
                     "--decisions-tsv", tsv_a, "--decisions-tsv", tsv_b, "--tag", "drift", "--json"],
                    stdin=source, universal_newlines=True)
            self.assertEqual([e["title"] for e in json.loads(filtered)], ["Switch optimizer", "Combined detour"])
            # Text output renders cleanly
            with open(SCRIPT) as source:
                text = subprocess.check_output(
                    [sys.executable, "-", "--living-dir", absent_living,
                     "--decisions-tsv", tsv_a, "--decisions-tsv", tsv_b],
                    stdin=source, universal_newlines=True)
            self.assertIn("4 of 4 entries; oldest first.", text)
            self.assertIn("[fit] Switch optimizer", text)
            self.assertIn("source: drift:recovery", text)
            self.assertIn("plan_row: explore:ep-9", text)

    def test_decisions_tsv_merges_with_living_and_handles_empty_or_missing(self):
        with tempfile.TemporaryDirectory() as root:
            tsv = os.path.join(root, "decisions.tsv")
            with open(tsv, "w", encoding="utf-8") as handle:
                handle.write(
                    "ts\tphase\tdecision\twhy\tevidence\tresult\tplan_row\tsource\n"
                    "2026-03-03T12:00:00Z\tfit\tTSV drift row\treason\tev\tok\t1\tdrift:agreement\n"
                )
            merged = run("--decisions-tsv", tsv)
            dates = [(e["date"], e["title"]) for e in merged if e["date"] in ("2026-03-01", "2026-03-03", "2026-03-05")]
            self.assertEqual([d for d, _ in dates], ["2026-03-01", "2026-03-03", "2026-03-05"])
            self.assertEqual(dates[1][1], "TSV drift row")

            planned_only = os.path.join(root, "planned.tsv")
            with open(planned_only, "w", encoding="utf-8") as handle:
                handle.write(
                    "ts\tphase\tdecision\twhy\tevidence\tresult\tplan_row\tsource\n"
                    "2026-03-02T12:00:00Z\tstart\t\t\t\t\t\t\n"
                    "2026-03-02T12:05:00Z\tfit\tPlanned\tper plan\tev\tok\t1\tuser\n"
                )
            with open(SCRIPT) as source:
                proc = subprocess.run(
                    [sys.executable, "-", "--living-dir", os.path.join(root, "nope"),
                     "--decisions-tsv", planned_only, "--json"],
                    stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout), [])

            with open(SCRIPT) as source:
                missing_proc = subprocess.run(
                    [sys.executable, "-", "--living-dir", os.path.join(root, "nope"),
                     "--decisions-tsv", os.path.join(root, "missing.tsv")],
                    stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(missing_proc.returncode, 1)
            self.assertIn("missing:", missing_proc.stderr)


if __name__ == "__main__":
    unittest.main()
