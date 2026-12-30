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
            self.assertIn(LEGACY_SCHEMA, (root / ".lucid-lab" / "receipts.jsonl").read_text(encoding="utf-8"))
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
            self.assertEqual((root / ".mycelium" / "plugin-root").read_text(encoding="utf-8").strip(), str(REPO))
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

    def test_symlinked_legacy_folder_is_unlinked_and_its_target_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            shared = Path(tmp) / "shared"
            (repo / ".lucid-lab").mkdir(parents=True)
            shared.mkdir()
            (shared / "x.json").write_text("{}\n", encoding="utf-8")
            (repo / LEGACY_STATE).symlink_to(shared)
            (repo / ".gitignore").write_text(LEGACY_STATE + "/\n", encoding="utf-8")

            proc = subprocess.run([str(LL), "migrate", "--repo", str(repo), "--json"], cwd=str(REPO), text=True,
                                  capture_output=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((repo / ".lucid-lab" / "x.json").is_file())
            self.assertFalse((repo / LEGACY_STATE).is_symlink())
            self.assertTrue((shared / "x.json").is_file())
            self.assertIn(".lucid-lab", (repo / ".gitignore").read_text(encoding="utf-8"))

    def test_links_into_the_legacy_folder_never_delete_the_only_copy(self):
        def whole(old, new):  # .lucid-lab is a link to the legacy folder
            old.mkdir()
            new.symlink_to(old.name)

        def inside(old, new):  # .lucid-lab is a folder of the legacy folder
            (old / "new").mkdir(parents=True)
            new.symlink_to(old / "new")

        def around(old, new):  # .lucid-lab holds the legacy folder
            (new / "old").mkdir(parents=True)
            old.symlink_to(new / "old")

        def entry(old, new):  # one entry of .lucid-lab links into the legacy folder
            (old / "sub").mkdir(parents=True)
            (old / "sub" / "x.json").write_text("{}\n", encoding="utf-8")
            new.mkdir()
            (new / "sub").symlink_to(old / "sub")

        def dead(old, new):
            old.mkdir()
            new.symlink_to("nowhere")

        for layout in (whole, inside, around, entry, dead):
            with self.subTest(layout.__name__), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                old, new = repo / LEGACY_STATE, repo / ".lucid-lab"
                layout(old, new)
                (old / "keep.txt").write_text("only copy\n", encoding="utf-8")

                proc = self.run_cli("--repo", str(repo))

                self.assertEqual(proc.returncode, 1, proc.stderr)
                self.assertIn("symlink", json.loads(proc.stdout)["problems"][0])
                self.assertEqual((old / "keep.txt").read_text(encoding="utf-8"), "only copy\n")

    def test_compatibility_link_to_the_new_folder_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            old, new = repo / LEGACY_STATE, repo / ".lucid-lab"
            new.mkdir()
            (new / "gate.json").write_text("{}\n", encoding="utf-8")
            old.symlink_to(new.name)

            proc = self.run_cli("--repo", str(repo))

            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertFalse(old.is_symlink())
            self.assertEqual((new / "gate.json").read_text(encoding="utf-8"), "{}\n")

    def test_clashing_file_keeps_the_legacy_tree_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / LEGACY_STATE, root / ".lucid-lab"
            old.mkdir()
            new.mkdir()
            (old / "gate.json").write_text('{"preset": "strict"}\n', encoding="utf-8")
            (new / "gate.json").write_text('{"preset": "standard"}\n', encoding="utf-8")
            (old / "note.json").write_text(json.dumps({"schema": LEGACY_SCHEMA}), encoding="utf-8")
            (root / ".gitignore").write_text(f"{LEGACY_STATE}/\n", encoding="utf-8")

            for _ in range(2):  # a rerun must not see its own rewrite as a new clash
                proc = self.run_cli("--repo", str(root))
                self.assertEqual(proc.returncode, 1, proc.stderr)
                problems = json.loads(proc.stdout)["problems"]
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("gate.json: differs", problems[0])
            self.assertIn("strict", (old / "gate.json").read_text(encoding="utf-8"))
            self.assertIn("standard", (new / "gate.json").read_text(encoding="utf-8"))
            gi = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
            self.assertEqual(gi, [f"{LEGACY_STATE}/", ".lucid-lab/"])

    def test_gated_repo_does_not_take_legacy_gate_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / LEGACY_STATE, root / ".lucid-lab"
            (old / "approvals").mkdir(parents=True)
            new.mkdir()
            (new / "gate.json").write_text("{}\n", encoding="utf-8")
            (new / "receipts.jsonl").write_text('{"id": 1}\n', encoding="utf-8")
            (old / "receipts.jsonl").write_text('{"id": 1}\n{"id": 2}\n', encoding="utf-8")
            (old / "off.json").write_text("{}\n", encoding="utf-8")
            (old / "approvals" / "0123abcd.json").write_text("{}\n", encoding="utf-8")

            proc = self.run_cli("--repo", str(root))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertEqual(len(json.loads(proc.stdout)["problems"]), 3)
            self.assertFalse((new / "off.json").exists())
            self.assertFalse((new / "approvals").exists())
            self.assertEqual((new / "receipts.jsonl").read_text(encoding="utf-8"), '{"id": 1}\n')
            self.assertTrue((old / "off.json").is_file())

    def test_gated_repo_does_not_take_legacy_repins_or_cards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old, new = root / LEGACY_STATE, root / ".lucid-lab"
            (new / "repins").mkdir(parents=True)
            (new / "gate.json").write_text("{}\n", encoding="utf-8")
            (new / "repins" / "0123abcd.jsonl").write_text('{"ts": 1}\n', encoding="utf-8")
            (old / "repins").mkdir(parents=True)
            (old / "repins" / "0123abcd.jsonl").write_text('{"ts": 1}\n{"ts": 9999999999}\n', encoding="utf-8")
            for name in ("pending/s1.json", "write-pending/a.json", "launches/k.json", "tools.json"):
                (old / name).parent.mkdir(exist_ok=True)
                (old / name).write_text("{}\n", encoding="utf-8")

            proc = self.run_cli("--repo", str(root))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            problems = json.loads(proc.stdout)["problems"]
            self.assertEqual(len(problems), 5, problems)
            self.assertEqual((new / "repins" / "0123abcd.jsonl").read_text(encoding="utf-8"), '{"ts": 1}\n')
            for name in ("pending", "write-pending", "launches", "tools.json"):
                self.assertFalse((new / name).exists(), name)
                self.assertTrue((old / name).exists(), name)

    def test_committed_legacy_names_are_migrated_without_a_marker_folder(self):
        texts = {".gitignore": f"{LEGACY_STATE}/\n",
                 "x/manuscript_checks.json": json.dumps({"schema": LEGACY_SCHEMA})}
        for name, text in texts.items():  # either trace alone is enough
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(text, encoding="utf-8")
                proc = self.run_cli("--repo", tmp)
                self.assertEqual(proc.returncode, 0, name + proc.stderr)
                self.assertNotIn(LEGACY_STATE[1:], path.read_text(encoding="utf-8"))

    def test_artifacts_only_repo_can_be_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / LEGACY_ARTIFACTS).mkdir()
            for _ in range(2):
                self.assertEqual(self.run_cli("--repo", tmp).returncode, 0)

    def test_unrelated_repo_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            gi = Path(tmp) / ".gitignore"
            gi.write_text("*.log\n*.log\n", encoding="utf-8")
            self.assertEqual(self.run_cli("--repo", tmp).returncode, 2)
            self.assertEqual(gi.read_text(encoding="utf-8"), "*.log\n*.log\n")

    def test_frozen_records_are_not_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = json.dumps({"schema": LEGACY_SCHEMA, "plan": f"write {LEGACY_STATE}/x"})
            for sub in ("approvals", "approval-instances"):
                (root / LEGACY_STATE / sub).mkdir(parents=True)
                (root / LEGACY_STATE / sub / "a.json").write_text(text, encoding="utf-8")
            (root / LEGACY_STATE / "plan.md").write_text(f"{LEGACY_STATE}/x\n", encoding="utf-8")
            migrate.migrate_repo(root, plugin_root=REPO)
            for sub in ("approvals", "approval-instances"):
                self.assertEqual((root / ".lucid-lab" / sub / "a.json").read_text(encoding="utf-8"), text)
            self.assertEqual((root / ".lucid-lab" / "plan.md").read_text(encoding="utf-8"), f"{LEGACY_STATE}/x\n")

    def test_versioned_cache_hooks_are_repointed_and_backfill_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / ".living").mkdir(parents=True)
            (root / ".claude").mkdir()
            old = Path(tmp) / ".claude/plugins/cache/mycelium/mycelium/0.11.0/skills/core/hooks"
            old.mkdir(parents=True)
            (old / "mycelium-health.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            settings = root / ".claude" / "settings.local.json"
            settings.write_text(json.dumps({"hooks": {"SessionStart": [{"matcher": "", "hooks": [
                {"type": "command", "command": str(old / "mycelium-health.sh")}]}]}}), encoding="utf-8")

            proc = self.run_cli("--repo", str(root))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            json.loads(proc.stdout)  # installer chatter must not reach stdout
            text = settings.read_text(encoding="utf-8")
            self.assertNotIn(str(old), text)
            self.assertIn(str(REPO / "skills/core/hooks/mycelium-health.sh"), text)
            self.assertTrue((root / "todo" / "TODO_REGISTRY.md").is_file())
            self.assertTrue((root / "MYCELIUM.md").is_file())

    def test_hand_edited_old_hook_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / ".living").mkdir(parents=True)
            (root / ".claude").mkdir()
            hook = Path(tmp) / ".claude/plugins/cache/mycelium/mycelium/0.11.0/skills/core/hooks/mycelium-health.sh"
            hook.parent.mkdir(parents=True)
            hook.write_text("#!/bin/sh\n", encoding="utf-8")
            command = f"{hook} --edited-by-hand"
            (root / ".claude" / "settings.local.json").write_text(json.dumps({"hooks": {"SessionStart": [
                {"matcher": "", "hooks": [{"type": "command", "command": command}]}]}}), encoding="utf-8")
            proc = self.run_cli("--repo", str(root))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("still runs another install", json.loads(proc.stdout)["problems"][0])

    def test_unclosed_fence_stops_before_anything_moves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".living").mkdir()
            (root / ".living" / "learnings.md").write_text("```\nopen\n", encoding="utf-8")
            (root / LEGACY_STATE).mkdir()
            proc = self.run_cli("--repo", str(root))
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("nothing changed", json.loads(proc.stdout)["problems"][0])
            self.assertTrue((root / LEGACY_STATE).is_dir())

    def test_wrong_path_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in (("--repo", tmp + "/typo"), ("--repo", tmp), ("--scan", tmp)):
                self.assertEqual(self.run_cli(*args).returncode, 2, args)

    def test_old_plugin_still_installed_is_warned_about(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            (home / ".claude" / "plugins").mkdir(parents=True)
            (home / ".codex").mkdir()
            (home / ".claude" / "plugins" / "installed_plugins.json").write_text(
                json.dumps({"plugins": {"mycelium@mycelium": [], "lucid-lab@lucid-lab": []}}), encoding="utf-8")
            (home / ".codex" / "config.toml").write_text(
                '[plugins."mycelium@mycelium"]\nenabled = true\n', encoding="utf-8")
            root = Path(tmp) / "repo"
            (root / ".lucid-lab").mkdir(parents=True)
            (root / ".mycelium").mkdir()
            (root / "CLAUDE.md").write_text("Run /mycelium:develop then /mycelium:analyze.\n", encoding="utf-8")

            proc = self.run_cli("--repo", str(root), home=home)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            warnings = "\n".join(json.loads(proc.stdout)["warnings"])
            self.assertIn("claude plugin uninstall mycelium@mycelium", warnings)
            self.assertIn("codex plugin remove mycelium@mycelium", warnings)
            self.assertIn("/mycelium:develop has no successor", warnings)
            claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("/mycelium:develop then /lucid-lab:analyze", claude)

    def test_skill_remap_is_disjoint_from_retired_skills(self):
        self.assertTrue(set(migrate.SKILL_REMAP).isdisjoint(migrate.RETIRED_SKILLS))
        self.assertNotIn("lifecycle-audit", migrate.SKILL_REMAP)
        self.assertIn("lifecycle-audit", migrate.RETIRED_SKILLS)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".lucid-lab").mkdir()
            (root / ".mycelium").mkdir()
            (root / "CLAUDE.md").write_text("Run /mycelium:lifecycle-audit and /mycelium:manuscript-audit.\n", encoding="utf-8")
            res = migrate.migrate_repo(root, plugin_root=REPO)
            claude = (root / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("/mycelium:lifecycle-audit", claude)
            self.assertIn("/lucid-lab:verify", claude)
            self.assertTrue(any("lifecycle-audit has no successor" in w for w in res["warnings"]), res["warnings"])

    def run_cli(self, *args, home=None):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")}
        if home:
            env["HOME"] = str(home)
        return subprocess.run([str(LL), "migrate", *args, "--json"], cwd=str(REPO), env=env,
                              text=True, capture_output=True, check=False)


if __name__ == "__main__":
    unittest.main()
