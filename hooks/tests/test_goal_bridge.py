"""Unit tests for hooks/goal_bridge.py and Antigravity /goal gate bridge."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
sys.dont_write_bytecode = True

import antigravity  # noqa: E402
import gate  # noqa: E402
import goal_bridge  # noqa: E402
import resume_run  # noqa: E402


class GoalBridgeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.addCleanup(shutil.rmtree, self.home, True)
        self.cid = "22222222-3333-4444-5555-666666666666"
        self.art_dir = os.path.join(self.home, ".gemini", "antigravity-cli", "brain", self.cid)
        os.makedirs(self.art_dir, exist_ok=True)
        self.transcript = os.path.join(self.art_dir, "transcript.jsonl")
        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True}))
        self.plan_hash = "a1b2c3d4"
        self.write(
            ".lucid-lab/approvals/{}.json".format(self.plan_hash),
            json.dumps({
                "hash": self.plan_hash,
                "session_id": self.cid,
                "approved_at": time.time(),
                "plan": "Outputs: analysis/de/outputs/res.csv (overwrite)\nPlan status: READY\n",
            }),
        )

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def write_transcript(self, records):
        path = os.path.join(self.art_dir, "transcript_full.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            for r in records:
                handle.write(json.dumps(r) + "\n")
        return path

    def base_event(self, **extra):
        data = {
            "conversationId": self.cid,
            "cwd": self.root,
            "workspacePaths": [self.root],
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
        }
        data.update(extra)
        return data

    def test_start_rejects_unapproved_and_seeds_outputs_and_binds_owner(self):
        old_cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old_cwd)
        self.assertEqual(goal_bridge.main(["start", "--plan", "deadbeef", "--session", self.cid]), 1)

        recipe = self.write("analysis/de/plans/validation_recipe.md", "| L1.1 | script | gap |\n| L2.1 | bio | gap |\n")
        self.assertTrue(os.path.isfile(recipe))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ANTIGRAVITY_CONVERSATION_ID", None)
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            code = goal_bridge.main(["start", "--plan", self.plan_hash, "--analysis", "analysis/de"])
        self.assertEqual(code, 0)
        pending = goal_bridge.load_goal(self.root, "pending")
        self.assertEqual(pending["state"], "pending_owner")
        self.assertEqual(pending["target_outputs"], ["analysis/de/outputs/res.csv"])
        self.assertEqual(pending["validation_recipe_path"], "analysis/de/plans/validation_recipe.md")

        goal_bridge.post_tool(
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "hooks/ll goal start --plan " + self.plan_hash}}},
            self.root,
            self.cid,
        )
        bound = goal_bridge.load_goal(self.root, self.cid)
        self.assertEqual(bound["owner"], self.cid)
        self.assertEqual(bound["state"], "active")
        self.assertIsNone(goal_bridge.load_goal(self.root, "pending"))

    def test_parse_validation_recipe_layers_and_unparseable_warning(self):
        recipe = self.write(
            "analysis/de/plans/validation_recipe.md",
            "| L1.1 | smoke | pass |\n| L1.2 | lint | gap |\n| L2.1 | bio | fail |\n",
        )
        b_l1, warn = goal_bridge.parse_validation_recipe(recipe, required_layers=["L1"])
        self.assertIsNone(warn)
        self.assertEqual([k for k, _ in b_l1], ["vr:L1.2:gap"])
        b_both, _ = goal_bridge.parse_validation_recipe(recipe, required_layers=["L1", "L2"])
        self.assertEqual([k for k, _ in b_both], ["vr:L1.2:gap", "vr:L2.1:fail"])
        b_explicit, _ = goal_bridge.parse_validation_recipe(recipe, required_checks=["L2.1"])
        self.assertEqual([k for k, _ in b_explicit], ["vr:L2.1:fail"])

        bad = self.write("analysis/de/plans/bad_recipe.md", "No markdown table here.\n")
        b_bad, warn_bad = goal_bridge.parse_validation_recipe(bad, required_layers=["L1"])
        self.assertEqual(b_bad, [])
        self.assertIsNotNone(warn_bad)

    def test_gate_goal_pause_ignores_gated_mode_keeps_legacy_bypass(self):
        goal_bridge.save_goal(self.root, self.cid, goal_bridge._default_goal_record(owner=self.cid, plan_hash=self.plan_hash))
        skip, _note = gate.goal_pause(["gate.py", "prompt"], {"session_id": self.cid, "prompt": "hi"}, self.root)
        self.assertFalse(skip)

        legacy_cid = "legacy-session"
        legacy_path = goal_bridge.goal_path(self.root, legacy_cid)
        os.makedirs(os.path.dirname(legacy_path), exist_ok=True)
        with open(legacy_path, "w", encoding="utf-8") as handle:
            json.dump({"set_at": time.time(), "condition": "old", "transcript_offset": 0}, handle)
        skip_legacy, _ = gate.goal_pause(["gate.py", "prompt"], {"session_id": legacy_cid, "prompt": "hi"}, self.root)
        self.assertTrue(skip_legacy)

    def test_post_invocation_terminate_pre_invocation_lock_and_unlock(self):
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Choice needed.\nHuman gate: UNPLANNED_CHOICE — pick filter\n"},
        ])
        post_out = antigravity.dispatch_event("PostInvocation", self.base_event(invocationNum=0, initialNumSteps=1))
        self.assertEqual(post_out.get("terminationBehavior"), "terminate")
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "paused_at_gate")

        # Automated retry with no new USER_EXPLICIT step stays terminated.
        lock_out = antigravity.dispatch_event("PreInvocation", self.base_event(invocationNum=0, lastUserInput=""))
        self.assertEqual(lock_out.get("terminationBehavior"), "terminate")

        # PreToolUse safety belt denies mutating commands/edits while paused; allows read-only & HANDOFF.md.
        deny_cmd = antigravity.dispatch_event("PreToolUse", self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": "python fit.py"}}))
        self.assertEqual(deny_cmd["decision"], "deny")
        allow_ro = antigravity.dispatch_event("PreToolUse", self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": "git status"}}))
        self.assertEqual(allow_ro["decision"], "allow")
        allow_handoff = antigravity.dispatch_event("PreToolUse", self.base_event(toolCall={"name": "write_file", "args": {"Path": os.path.join(self.root, "HANDOFF.md"), "Content": "x"}}))
        self.assertEqual(allow_handoff["decision"], "allow")
        deny_edit = antigravity.dispatch_event("PreToolUse", self.base_event(toolCall={"name": "write_file", "args": {"Path": os.path.join(self.root, "fit.py"), "Content": "x"}}))
        self.assertEqual(deny_edit["decision"], "deny")

        # Genuine human answer unlocks UNPLANNED_CHOICE.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Human gate: UNPLANNED_CHOICE — pick filter\n"},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nuse min_cells=10\n</USER_REQUEST>"},
        ])
        unlock_out = antigravity.dispatch_event("PreInvocation", self.base_event(invocationNum=0, lastUserInput="use min_cells=10"))
        self.assertNotEqual(unlock_out.get("terminationBehavior"), "terminate")
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "active")

    def test_ready_pause_non_approve_moves_to_awaiting_approval_and_approve_unlocks(self):
        goal_bridge.pause_at_gate(self.root, self.cid, "READY", plan_hash=self.plan_hash, user_step=0)
        goal_bridge.on_pre_invocation_after_prompt(self.root, self.cid, "why that threshold?", user_step=2)
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "awaiting_approval")

        goal_bridge.pause_at_gate(self.root, self.cid, "READY", plan_hash=self.plan_hash, user_step=2)
        goal_bridge.on_pre_invocation_after_prompt(self.root, self.cid, "approve " + self.plan_hash, user_step=4)
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "active")

    def test_stop_continuation_caps_stall_and_one_shot_handoff(self):
        rec = goal_bridge._default_goal_record(
            owner=self.cid,
            plan_hash=self.plan_hash,
            target_outputs=["analysis/de/outputs/res.csv"],
            max_iterations=5,
            max_continuations_per_turn=3,
            auto_handoff=True,
        )
        goal_bridge.save_goal(self.root, self.cid, rec)

        # Iteration 1 continues.
        r1 = goal_bridge.handle_stop(self.root, self.cid, "working")
        self.assertIn("iteration 1/5", r1)
        # Same blocker twice more -> stall stops into 1-shot finishing_handoff.
        r2 = goal_bridge.handle_stop(self.root, self.cid, "still missing")
        self.assertIn("iteration 2/5", r2)
        r3 = goal_bridge.handle_stop(self.root, self.cid, "still missing")
        self.assertIn("stall", r3)
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "finishing_handoff")
        rs = resume_run.load(self.root)
        self.assertEqual(rs["state"], "requested")
        self.assertEqual(rs["reason"], "goal_blocked")
        # Next Stop after 1-shot attempt finishes cleanly as blocked.
        self.assertIsNone(goal_bridge.handle_stop(self.root, self.cid, "done handoff"))
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "blocked")

        # Complete path with output present -> finishing_handoff -> armed -> done.
        resume_run.drop(self.root)
        self.write("analysis/de/outputs/res.csv", "a\n1\n")
        rec2 = goal_bridge._default_goal_record(owner=self.cid, plan_hash=self.plan_hash, target_outputs=["analysis/de/outputs/res.csv"])
        goal_bridge.save_goal(self.root, self.cid, rec2)
        self.assertIn("All goal criteria", goal_bridge.handle_stop(self.root, self.cid, "done"))
        self.assertEqual(resume_run.load(self.root)["reason"], "goal_done")
        self.write("HANDOFF.md", "# Handoff\n\n## Next action\nCheck outputs.\n")
        resume_run.save(self.root, {"state": "armed", "owner": self.cid, "armed": time.time()})
        self.assertIsNone(goal_bridge.handle_stop(self.root, self.cid, "armed"))
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "done")

    def test_sticky_companion_blockers_persist_until_file_changes(self):
        script = self.write("analysis/de/fit.py", "print(1)\n")
        rec = goal_bridge._default_goal_record(owner=self.cid, plan_hash=self.plan_hash)
        goal_bridge.save_goal(self.root, self.cid, rec)
        ev1 = goal_bridge.evaluate(self.root, rec, self.cid, companion_block_reasons=["analysis/de/fit.py missing check"])
        self.assertEqual(len(ev1["open_blockers"]), 1)
        # Unchanged file stays sticky even when companion_block_reasons is empty on next Stop.
        ev2 = goal_bridge.evaluate(self.root, rec, self.cid, companion_block_reasons=[])
        self.assertEqual(len(ev2["open_blockers"]), 1)
        # Editing file clears the sticky blocker.
        with open(script, "w", encoding="utf-8") as handle:
            handle.write("print(222)\n")
        ev3 = goal_bridge.evaluate(self.root, rec, self.cid, companion_block_reasons=[])
        self.assertEqual(ev3["open_blockers"], [])

    def test_task_track_suppression_and_slurm_watch_budget(self):
        rec = goal_bridge._default_goal_record(
            owner=self.cid,
            plan_hash=self.plan_hash,
            target_outputs=["analysis/de/outputs/res.csv"],
            slurm_watch={"enabled": True, "job_ids": ["12345"], "cron": "*/10 * * * *", "max_running_jobs": 10},
        )
        goal_bridge.save_goal(self.root, self.cid, rec)
        self.assertTrue(goal_bridge.suppress_task_track_stop(self.root, self.cid))
        with mock.patch.object(goal_bridge.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="12345 R\n")):
            self.assertIsNone(goal_bridge.handle_stop(self.root, self.cid, "waiting on slurm"))
        with mock.patch.object(goal_bridge.subprocess, "run", side_effect=subprocess.TimeoutExpired(["squeue"], 2.0)):
            ev = goal_bridge.evaluate(self.root, rec, self.cid, budget=0.5)
            self.assertFalse(ev["slurm_active"])
        rec["state"] = "done"
        goal_bridge.save_goal(self.root, self.cid, rec)
        self.assertFalse(goal_bridge.suppress_task_track_stop(self.root, self.cid))


if __name__ == "__main__":
    unittest.main()
