"""Tests for skills/init/scripts/migrate.py and `hooks/ll migrate`.

Run: python3.12 skills/init/tests/test_migrate_lucid_lab.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
REPO = SKILL.parents[1]
LL = REPO / "hooks" / "ll"
sys.path.insert(0, str(SKILL / "scripts"))

import migrate  # noqa: E402

LEGACY_STATE = ".mycelium-" + "extra"
LEGACY_ARTIFACTS = ".mycelium-" + "extra-artifacts"
LEGACY_SCHEMA = "mycelium-" + "extra.receipt.v1"
LEGACY_CMD_OLD = "/mycelium-" + "extra:analysis-report"
LEGACY_MYC_CMD = "/mycelium:analyze"


class MigrateTests(unittest.TestCase):
    def test_pure_legacy_extra_repo_dry_run_real_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / LEGACY_STATE
            state.mkdir()
            (state / "gate.json").write_text('{"preset": "standard"}\n', encoding="utf-8")
            (state / "receipts.jsonl").write_text(
                json.dumps({"schema": LEGACY_SCHEMA, "cwd": "."}) + "\n",
                encoding="utf-8",
            )
            (root / LEGACY_ARTIFACTS).mkdir()
            (root / LEGACY_ARTIFACTS / "deck.html").write_text("<html></html>", encoding="utf-8")
            (root / ".gitignore").write_text(f"{LEGACY_STATE}/\n{LEGACY_ARTIFACTS}/\n", encoding="utf-8")

            dry = migrate.migrate_repo(root, plugin_root=REPO, dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertTrue(state.exists())
            self.assertFalse((root / ".lucid-lab").exists())

            res = migrate.migrate_repo(root, plugin_root=REPO)
            self.assertFalse(res["dry_run"])
            self.assertFalse(state.exists())
            self.assertTrue((root / ".lucid-lab" / "gate.json").is_file())
            self.assertTrue((root / ".lucid-lab-artifacts" / "deck.html").is_file())
            self.assertIn("lucid-lab.receipt.v1", (root / ".lucid-lab" / "receipts.jsonl").read_text(encoding="utf-8"))
            gi = (root / ".gitignore").read_text(encoding="utf-8")
            self.assertIn(".lucid-lab/", gi)
            self.assertIn(".lucid-lab-artifacts/", gi)
            self.assertNotIn(LEGACY_STATE, gi)

            second = migrate.migrate_repo(root, plugin_root=REPO)
            self.assertEqual(second["steps"]["state_dir"], ["skipped (not present)"])
            self.assertEqual(second["steps"]["gitignore"], "skipped (already up-to-date)")
            self.assertEqual(second["steps"]["records"]["status"], "skipped (already up-to-date)")

    def test_combined_mycelium_and_extra_repo_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            living = root / ".living"
            living.mkdir()
            (living / "decisions.md").write_text("## [2026-01-01] Keep paired\n\n**Status**: active\n", encoding="utf-8")
            (living / "learnings.md").write_text("## [2026-01-01] Check seed\n\n**Status**: active\n", encoding="utf-8")
            conv = living / "conventions"
            conv.mkdir()
            (conv / "ACTIVE_CONVENTIONS.yaml").write_text("active_conventions:\n  - name: demo\n", encoding="utf-8")
            (root / "MYCELIUM.md").write_text("# Mycelium\n", encoding="utf-8")
            (root / "CLAUDE.md").write_text(
                f"## Quick Orientation\nUse {LEGACY_MYC_CMD} and {LEGACY_CMD_OLD} and $mycelium-extra:manuscript-audit.\n",
                encoding="utf-8",
            )
            (root / LEGACY_STATE).mkdir()
            (root / LEGACY_STATE / "gate.json").write_text("{}\n", encoding="utf-8")

            res = migrate.migrate_repo(root, plugin_root=REPO)
            self.assertEqual(res["steps"]["mycelium"]["status"], "applied")
            self.assertTrue((root / ".lucid-lab" / "gate.json").is_file())
            self.assertEqual((root / ".mycelium" / "plugin-root").read_text(encoding="utf-8").strip(), str(REPO / "mycelium"))
            claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("/lucid-lab:analyze", claude)
            self.assertIn("/lucid-lab:report", claude)
            self.assertIn("$lucid-lab:verify", claude)
            self.assertNotIn("/mycelium:", claude)
            self.assertIn("### [2026-01-01] Keep paired", (living / "decisions.md").read_text(encoding="utf-8"))

    def test_merges_dual_state_dirs_and_cli_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            repo_a = parent / "repo_a"
            repo_a.mkdir()
            (repo_a / LEGACY_STATE).mkdir()
            (repo_a / LEGACY_STATE / "receipts.jsonl").write_text('{"id": 1}\n{"id": 2}\n', encoding="utf-8")
            (repo_a / ".lucid-lab").mkdir()
            (repo_a / ".lucid-lab" / "receipts.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
            (repo_a / ".lucid-lab" / "gate.json").write_text("{}\n", encoding="utf-8")

            proc = subprocess.run(
                [str(LL), "migrate", "--scan", str(parent), "--json"],
                cwd=str(REPO),
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            reports = json.loads(proc.stdout)
            self.assertEqual(len(reports), 1)
            lines = (repo_a / ".lucid-lab" / "receipts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines, ['{"id": 1}', '{"id": 2}'])
            self.assertFalse((repo_a / LEGACY_STATE).exists())


if __name__ == "__main__":
    unittest.main()
