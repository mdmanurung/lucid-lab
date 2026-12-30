"""Capture concurrency and recoverability; real Mycelium updater is qualified separately."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SCRIPT = os.path.join(PLUGIN, "skills", "ideas", "scripts", "capture.py")
REAL_HELPER = os.path.join(PLUGIN, "skills", "core", "scripts", "upsert_table_row.py")


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.helper = os.path.join(self.root, "upsert.py")
        with open(self.helper, "w") as handle:
            handle.write("import sys\np,k,row=sys.argv[1:4]\n"
                         "with open(p) as h: lines=h.readlines()\n"
                         "lines=[l for l in lines if k not in l]\n"
                         "with open(p,'w') as h: h.write(''.join(lines)+row+'\\n')\n")
        self.idea = os.path.join(self.root, "input.txt")
        with open(self.idea, "w") as handle:
            handle.write("Same title for two ideas\nVerbatim | content.")

    def cmd(self, recover=False, helper=None):
        return [sys.executable, SCRIPT, "--plugin-root", PLUGIN, "--root", self.root,
                "--helper", helper or self.helper, "--python", sys.executable] + (
                    ["--recover"] if recover else ["--text-file", self.idea])

    def run_capture(self, **kwargs):
        return subprocess.run(self.cmd(**kwargs), stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_simultaneous_titles_retain_both_verbatim_ideas(self):
        jobs = [subprocess.Popen(self.cmd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(2)]
        for job in jobs:
            out, err = job.communicate(timeout=15)
            self.assertEqual(job.returncode, 0, err)
        todo = os.path.join(self.root, "todo")
        files = [n for n in os.listdir(todo) if n.endswith(".md") and n != "TODO_REGISTRY.md"]
        self.assertEqual(len(files), 2)
        for name in files:
            with open(os.path.join(todo, name)) as handle:
                self.assertIn("Same title for two ideas\nVerbatim | content.", handle.read())
        with open(os.path.join(todo, "TODO_REGISTRY.md")) as handle:
            registry = handle.read()
        for name in files:
            self.assertEqual(registry.count("[{}]({})".format(name, name)), 1)

    def test_huge_single_token_still_publishes(self):
        with open(self.idea, "w") as handle:
            handle.write("A" * 300000)
        result = self.run_capture()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failed_publication_retains_text_and_recovery_is_idempotent(self):
        self.assertEqual(self.run_capture(helper="/missing/helper").returncode, 1)
        todo = os.path.join(self.root, "todo")
        note = next(os.path.join(todo, n) for n in os.listdir(todo) if n.endswith(".json"))
        with open(note) as handle:
            record = json.load(handle)
        self.assertFalse(record["published"])
        for i in range(2):
            self.assertEqual(self.run_capture(recover=True).returncode, 0)
        with open(os.path.join(todo, "TODO_REGISTRY.md")) as handle:
            self.assertEqual(handle.read().count(record["key"]), 1)

    def test_changed_item_is_not_overwritten_during_recovery(self):
        self.run_capture(helper="/missing/helper")
        todo = os.path.join(self.root, "todo")
        name = next(n for n in os.listdir(todo) if n.endswith(".md") and n != "TODO_REGISTRY.md")
        path = os.path.join(todo, name)
        with open(path, "w") as handle:
            handle.write("human edits")
        self.assertEqual(self.run_capture(recover=True).returncode, 1)
        with open(path) as handle:
            self.assertEqual(handle.read(), "human edits")

    def test_long_single_token_is_parked_with_a_bounded_filename(self):
        with open(self.idea, "w") as handle:
            handle.write("a" * 300 + " b c")
        result = self.run_capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        name = result.stdout.decode().strip().split("/")[-1]
        self.assertLessEqual(len(name), 70)

    def test_corrupt_recovery_record_is_named_not_a_bare_parser_error(self):
        todo = os.path.join(self.root, "todo")
        os.makedirs(todo)
        open(os.path.join(todo, ".capture-bad.json"), "w").close()
        result = self.run_capture()
        self.assertEqual(result.returncode, 1)
        self.assertIn(".capture-bad.json", result.stderr.decode())

    def test_success_unlinks_note_and_places_lock_outside_todo(self):
        result = self.run_capture()
        self.assertEqual(result.returncode, 0, result.stderr)
        todo = os.path.join(self.root, "todo")
        entries = sorted(os.listdir(todo))
        self.assertEqual(entries, ["TODO_REGISTRY.md", "same-title-for-two-ideas-verbatim-content.md"])
        todo_real = os.path.join(os.path.realpath(self.root), "todo")
        digest = hashlib.sha256(todo_real.encode("utf-8")).hexdigest()[:16]
        lock_file = os.path.join(os.path.realpath(tempfile.gettempdir()), "ll-capture-{}.lock".format(digest))
        self.assertTrue(os.path.isfile(lock_file))
        self.addCleanup(lambda p=lock_file: os.path.exists(p) and os.unlink(p))

    def test_lucid_lab_root_uses_lucid_lab_lock_and_no_todo_mycelium(self):
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        result = self.run_capture(helper=REAL_HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".lucid-lab", "locks", "ideas-capture.lock")))
        self.assertTrue(os.path.isdir(os.path.join(self.root, ".mycelium", "locks")))
        todo = os.path.join(self.root, "todo")
        self.assertEqual(sorted(os.listdir(todo)), ["TODO_REGISTRY.md", "same-title-for-two-ideas-verbatim-content.md"])

    def test_plain_root_cleans_transient_todo_mycelium_but_preserves_existing(self):
        result = self.run_capture(helper=REAL_HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        todo = os.path.join(self.root, "todo")
        self.assertEqual(sorted(os.listdir(todo)), ["TODO_REGISTRY.md", "same-title-for-two-ideas-verbatim-content.md"])
        # Control: pre-existing todo/.mycelium is preserved.
        marker = os.path.join(todo, ".mycelium", "keep")
        os.makedirs(os.path.dirname(marker))
        with open(marker, "w") as handle:
            handle.write("preserve\n")
        result = self.run_capture(helper=REAL_HELPER)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(os.path.isfile(marker))

    def test_failed_helper_surfaces_truncated_stderr_and_stdout(self):
        bad_err = os.path.join(self.root, "bad_err.py")
        with open(bad_err, "w") as handle:
            handle.write("import sys\nsys.stderr.write('BOOM:' + 'x' * 400 + 'TAIL_END')\nsys.exit(7)\n")
        result = self.run_capture(helper=bad_err)
        self.assertEqual(result.returncode, 1)
        err_text = result.stderr.decode()
        self.assertIn("exit 7", err_text)
        self.assertIn("BOOM:", err_text)
        self.assertNotIn("TAIL_END", err_text)
        todo = os.path.join(self.root, "todo")
        notes = [n for n in os.listdir(todo) if n.startswith(".capture-") and n.endswith(".json")]
        self.assertEqual(len(notes), 1)
        # Also recover cleans up the retained note once helper succeeds.
        self.assertEqual(self.run_capture(recover=True).returncode, 0)
        self.assertEqual([n for n in os.listdir(todo) if n.endswith(".json")], [])
        # Stdout-only failure is surfaced too.
        bad_out = os.path.join(self.root, "bad_out.py")
        with open(bad_out, "w") as handle:
            handle.write("import sys\nprint('STDOUT_FAILURE_DETAIL')\nsys.exit(3)\n")
        result = self.run_capture(helper=bad_out)
        self.assertEqual(result.returncode, 1)
        self.assertIn("STDOUT_FAILURE_DETAIL", result.stderr.decode())

    def test_stdin_without_plugin_root_exits_cleanly(self):
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT")}
        with open(SCRIPT, "rb") as source:
            result = subprocess.run([sys.executable, "-", "--root", self.root, "--text-file", self.idea],
                                    stdin=source, env=clean_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 1)
        err = result.stderr.decode()
        self.assertIn("--plugin-root", err)
        self.assertIn("hooks/ll ideas", err)
        self.assertNotIn("ModuleNotFoundError", err)
        self.assertNotIn("Traceback", err)

    def test_mycelium_locks_recognizes_lucid_lab_coordination_root(self):
        scripts_dir = os.path.join(PLUGIN, "skills", "core", "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import mycelium_locks
        proj = Path(self.root) / "proj"
        (proj / ".lucid-lab").mkdir(parents=True)
        target = proj / "todo" / "TODO_REGISTRY.md"
        self.assertEqual(mycelium_locks.coordination_root_for(target), Path(os.path.abspath(proj)))
        # Symlinked .lucid-lab is ignored.
        outside = Path(self.root) / "outside"
        outside.mkdir()
        linked_proj = Path(self.root) / "linked"
        linked_proj.mkdir()
        (linked_proj / ".lucid-lab").symlink_to(outside, target_is_directory=True)
        linked_target = linked_proj / "todo" / "TODO_REGISTRY.md"
        self.assertEqual(mycelium_locks.coordination_root_for(linked_target), Path(os.path.abspath(linked_target.parent)))


if __name__ == "__main__":
    unittest.main()
