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

        # Genuine human answer unlocks UNPLANNED_CHOICE and drops the synthetic pause cleanly.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Human gate: UNPLANNED_CHOICE — pick filter\n"},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nuse min_cells=10\n</USER_REQUEST>"},
        ])
        unlock_out = antigravity.dispatch_event("PreInvocation", self.base_event(invocationNum=0, lastUserInput="use min_cells=10"))
        self.assertNotEqual(unlock_out.get("terminationBehavior"), "terminate")
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

    def test_ready_pause_non_approve_moves_to_awaiting_approval_and_approve_unlocks(self):
        # Seed a real /goal contract (synthetic_pause=False) to verify real contract state transitions.
        goal_bridge.save_goal(
            self.root,
            self.cid,
            goal_bridge._default_goal_record(owner=self.cid, plan_hash=self.plan_hash, synthetic_pause=False),
        )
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

    def test_synthetic_ready_pause_resumes_cleanly_without_stop_handoff_hijack(self):
        self.write("analysis/de/fit.py", "print('fit')\n")
        plan_text = (
            "## Plan\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/de/fit.py` | default | user | check csv |\n\n"
            "Outputs: analysis/de/outputs/res.csv\n"
            "Plan status: READY\n"
        )
        # Normal /grill (no /goal start): PostInvocation sees Plan status: READY.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n/grill de\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan_text},
        ])
        post_out = antigravity.dispatch_event("PostInvocation", self.base_event(invocationNum=0, initialNumSteps=1))
        self.assertEqual(post_out.get("terminationBehavior"), "terminate")
        rec = goal_bridge.load_goal(self.root, self.cid)
        self.assertIsNotNone(rec)
        self.assertTrue(rec.get("synthetic_pause"))
        self.assertFalse(rec.get("auto_handoff"))
        self.assertEqual(rec.get("state"), "paused_at_gate")
        self.assertIn("paused_at_gate", goal_bridge.session_summary(self.root, self.cid) or "")

        # PreToolUse denies running analysis while paused.
        deny_cmd = antigravity.dispatch_event(
            "PreToolUse",
            self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": "python analysis/de/fit.py"}}),
        )
        self.assertEqual(deny_cmd["decision"], "deny")

        # PreInvocation with USER_EXPLICIT `approve <hash>` unlocks and drops the synthetic record.
        pending_hash = rec.get("paused_plan_hash") or self.plan_hash
        approve_cmd = "approve " + pending_hash
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n/grill de\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan_text},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n" + approve_cmd + "\n</USER_REQUEST>"},
        ])
        unlock_out = antigravity.dispatch_event("PreInvocation", self.base_event(invocationNum=0, lastUserInput=approve_cmd))
        self.assertNotEqual(unlock_out.get("terminationBehavior"), "terminate")
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        # Subsequent Stop returns {} with no continue hijack, no resume.json, and no HANDOFF.md nag.
        stop_out = antigravity.dispatch_event(
            "Stop",
            self.base_event(terminationReason="NO_TOOL_CALL", last_assistant_message="Finished fitting."),
        )
        self.assertEqual(stop_out, {})
        self.assertIsNone(resume_run.load(self.root))

        # Non-approval reply on synthetic READY pause also drops cleanly without creating awaiting_approval.
        goal_bridge.pause_at_gate(self.root, self.cid, "READY", plan_hash=self.plan_hash, user_step=2)
        goal_bridge.on_pre_invocation_after_prompt(self.root, self.cid, "why that threshold?", user_step=4)
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        # Belt-and-suspenders: synthetic record forced to active is ignored by summary/Stop and dropped.
        bad_syn = goal_bridge._default_goal_record(owner=self.cid, state="active", auto_handoff=False, synthetic_pause=True)
        goal_bridge.save_goal(self.root, self.cid, bad_syn)
        self.assertIsNone(goal_bridge.session_summary(self.root, self.cid))
        self.assertFalse(goal_bridge.suppress_task_track_stop(self.root, self.cid))
        self.assertIsNone(goal_bridge.handle_stop(self.root, self.cid, "done"))
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        # CLI `resume` drops synthetic pauses cleanly instead of promoting to active.
        old_cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old_cwd)
        goal_bridge.pause_at_gate(self.root, self.cid, "MANUAL_PAUSE", label="check")
        self.assertEqual(goal_bridge.main(["resume", "--session", self.cid]), 0)
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

    def test_real_goal_contract_still_promotes_and_runs_auto_handoff_after_ready_pause(self):
        self.write("analysis/de/fit.py", "print('fit')\n")
        real_rec = goal_bridge._default_goal_record(
            owner=self.cid,
            plan_hash=self.plan_hash,
            target_outputs=["analysis/de/outputs/res.csv"],
            auto_handoff=True,
            synthetic_pause=False,
        )
        goal_bridge.save_goal(self.root, self.cid, real_rec)

        plan_text = (
            "## Plan\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/de/fit.py` | default | user | check csv |\n\n"
            "Outputs: analysis/de/outputs/res.csv\n"
            "Plan status: READY\n"
        )
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n/grill de\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan_text},
        ])
        post_out = antigravity.dispatch_event("PostInvocation", self.base_event(invocationNum=0, initialNumSteps=1))
        self.assertEqual(post_out.get("terminationBehavior"), "terminate")
        paused = goal_bridge.load_goal(self.root, self.cid)
        self.assertEqual(paused["state"], "paused_at_gate")
        self.assertFalse(paused.get("synthetic_pause"))
        self.assertTrue(paused.get("auto_handoff"))
        self.assertEqual(paused.get("target_outputs"), ["analysis/de/outputs/res.csv"])

        # Resume with `approve` promotes the real contract back to active.
        pending_hash = paused.get("paused_plan_hash") or self.plan_hash
        approve_cmd = "approve " + pending_hash
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n/grill de\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan_text},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\n" + approve_cmd + "\n</USER_REQUEST>"},
        ])
        unlock_out = antigravity.dispatch_event("PreInvocation", self.base_event(invocationNum=0, lastUserInput=approve_cmd))
        self.assertNotEqual(unlock_out.get("terminationBehavior"), "terminate")
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "active")

        # Stop continues while target output is still missing.
        stop1 = antigravity.dispatch_event(
            "Stop",
            self.base_event(terminationReason="NO_TOOL_CALL", last_assistant_message="Still working."),
        )
        self.assertEqual(stop1.get("decision"), "continue")
        self.assertIn("analysis/de/outputs/res.csv", stop1.get("reason", ""))

        # Once target output exists, Stop arms HANDOFF.md via resume_run.
        self.write("analysis/de/outputs/res.csv", "gene,lfc\nA,1.2\n")
        stop2 = antigravity.dispatch_event(
            "Stop",
            self.base_event(terminationReason="NO_TOOL_CALL", last_assistant_message="Output written."),
        )
        self.assertEqual(stop2.get("decision"), "continue")
        self.assertIn("HANDOFF.md", stop2.get("reason", ""))
        self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "finishing_handoff")
        rs = resume_run.load(self.root)
        self.assertIsNotNone(rs)
        self.assertEqual(rs["reason"], "goal_done")

    def test_between_steps_breakpoint_enforcement_shadow_and_non_mutation_skip(self):
        self.write("analysis/demo/code/02_qc.py", "print('qc')\n")
        self.write("analysis/demo/code/03_fit.py", "print('fit')\n")
        # Approve a plan covering 02_qc.py and 03_fit.py so gate.py does not mask goal_bridge decisions.
        demo_plan = (
            "## Plan\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/demo/code/02_qc.py` | mad=3 | user | plot |\n"
            "| 2 | Run `analysis/demo/code/03_fit.py` | lfc=1 | user | csv |\n\n"
            "Plan status: READY\n"
        )
        gate.handle_event("stop", {"cwd": self.root, "session_id": self.cid, "last_assistant_message": demo_plan}, self.root)
        gate.handle_event("prompt", {"cwd": self.root, "session_id": self.cid, "prompt": "approve"}, self.root)

        # 1. Shadow mode: emits advisory notice only, never creates paused_at_gate or blocks PreToolUse/Stop.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"autonomy": "supervised", "enforcement": "shadow", "breakpoints": {"between_steps": ["02_qc"]}}),
        )
        norm_ok = {
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/02_qc.py"},
            "tool_response": {"exit_code": 0},
            "hook_event_name": "PostToolUse",
            "cwd": self.root,
            "session_id": self.cid,
            "host": "claude",
        }
        shadow_reply = goal_bridge.check_step_breakpoint(self.root, self.cid, norm_ok)
        self.assertIsInstance(shadow_reply, dict)
        self.assertIn("shadow", shadow_reply.get("systemMessage", ""))
        self.assertIn("02_qc", shadow_reply.get("systemMessage", ""))
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        self.write_transcript([
            {"step_index": 1, "status": "DONE", "exit_code": 0, "content": "ok"},
        ])
        antigravity.dispatch_event(
            "PostToolUse",
            self.base_event(
                stepIdx=1,
                toolCall={"id": "c1", "name": "run_command", "args": {"CommandLine": "python3 analysis/demo/code/02_qc.py"}},
            ),
        )
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))
        pre_shadow = antigravity.dispatch_event(
            "PreToolUse",
            self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": "python3 analysis/demo/code/03_fit.py"}}),
        )
        self.assertEqual(pre_shadow["decision"], "allow")
        stop_shadow = antigravity.dispatch_event(
            "Stop",
            self.base_event(terminationReason="NO_TOOL_CALL", last_assistant_message="Shadow done."),
        )
        self.assertEqual(stop_shadow, {})

        # 2. Enforce mode: read-only commands and failed/background commands do NOT arm STEP_BREAKPOINT.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"autonomy": "supervised", "enforcement": "enforce", "breakpoints": {"between_steps": ["02_qc"]}}),
        )
        for ro_cmd in (
            "cat analysis/demo/code/02_qc.py",
            "grep -n qc analysis/demo/code/02_qc.py",
            "ls -la analysis/demo/code/02_qc.py",
            "git diff analysis/demo/code/02_qc.py",
        ):
            ro_ev = dict(norm_ok, tool_input={"command": ro_cmd})
            self.assertIsNone(goal_bridge.check_step_breakpoint(self.root, self.cid, ro_ev), ro_cmd)
            self.assertIsNone(goal_bridge.load_goal(self.root, self.cid), ro_cmd)

        # Failed exit_code=1, background, missing exit status on antigravity, and non-Bash tools must skip.
        failed_ev = dict(norm_ok, tool_response={"exit_code": 1})
        self.assertIsNone(goal_bridge.check_step_breakpoint(self.root, self.cid, failed_ev))
        bg_ev = dict(norm_ok, tool_input={"command": "python3 analysis/demo/code/02_qc.py", "run_in_background": True})
        self.assertIsNone(goal_bridge.check_step_breakpoint(self.root, self.cid, bg_ev))
        unknown_ag_ev = {
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/02_qc.py"},
            "hook_event_name": "PostToolUse",
            "cwd": self.root,
            "session_id": self.cid,
            "host": "antigravity",
        }
        self.assertIsNone(goal_bridge.check_step_breakpoint(self.root, self.cid, unknown_ag_ev))
        edit_ev = dict(norm_ok, tool_name="Edit", tool_input={"file_path": "analysis/demo/code/02_qc.py"})
        self.assertIsNone(goal_bridge.check_step_breakpoint(self.root, self.cid, edit_ev))
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        # Succeeding python3 02_qc.py arms synthetic STEP_BREAKPOINT pause.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nrun qc\n</USER_REQUEST>"},
            {"step_index": 1, "status": "DONE", "exit_code": 0, "content": "qc ok"},
        ])
        antigravity.dispatch_event(
            "PostToolUse",
            self.base_event(
                stepIdx=1,
                toolCall={"id": "c2", "name": "run_command", "args": {"CommandLine": "python3 analysis/demo/code/02_qc.py"}},
            ),
        )
        bp_rec = goal_bridge.load_goal(self.root, self.cid)
        self.assertIsNotNone(bp_rec)
        self.assertEqual(bp_rec["state"], "paused_at_gate")
        self.assertEqual(bp_rec["pause_reason"], "STEP_BREAKPOINT:02_qc")
        self.assertTrue(bp_rec.get("synthetic_pause"))
        self.assertFalse(bp_rec.get("auto_handoff"))

        # Next PreToolUse is denied while paused at the breakpoint.
        pre_denied = antigravity.dispatch_event(
            "PreToolUse",
            self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": "python3 analysis/demo/code/03_fit.py"}}),
        )
        self.assertEqual(pre_denied["decision"], "deny")

        # User reply clears the synthetic breakpoint so subsequent Stop does NOT hijack into HANDOFF.md.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nrun qc\n</USER_REQUEST>"},
            {"step_index": 1, "status": "DONE", "exit_code": 0, "content": "qc ok"},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nqc looks good, continue\n</USER_REQUEST>"},
        ])
        unlock_out = antigravity.dispatch_event(
            "PreInvocation",
            self.base_event(invocationNum=0, lastUserInput="qc looks good, continue"),
        )
        self.assertNotEqual(unlock_out.get("terminationBehavior"), "terminate")
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))
        stop_after = antigravity.dispatch_event(
            "Stop",
            self.base_event(terminationReason="NO_TOOL_CALL", last_assistant_message="Continued cleanly."),
        )
        self.assertEqual(stop_after, {})
        self.assertIsNone(resume_run.load(self.root))

    def test_paused_check_tool_blocks_shell_injection_and_goal_clear_bypass(self):
        goal_bridge.pause_at_gate(self.root, self.cid, "UNPLANNED_CHOICE", label="pick filter")

        denied_cmds = [
            "echo hi | python3 evil.py",
            "git status && python3 evil.py",
            "git status; rm -f a.py",
            "echo $(python3 evil.py)",
            'echo "$(python3 evil.py)"',
            "echo `python3 evil.py`",
            "cat <(python3 evil.py)",
            "echo hi >(python3 evil.py)",
            "git status > out.txt",
            "git status >> out.txt",
            "git status >| out.txt",
            "git status &> out.txt",
            "git status <> out.txt",
            "echo hi | tee out.txt",
            "git -c core.pager='python3 evil.py' status",
            "git diff --output=out.txt",
            "GIT_PAGER='python3 evil.py' git log",
            "rg --pre evil foo",
            "hooks/ll goal clear",
            "hooks/ll goal resume",
            "hooks/ll handoff arm",
            "hooks/ll goal clear && python3 evil.py",
            "hooks/ll goal status; python3 evil.py",
            "",
        ]
        for cmd in denied_cmds:
            ag_out = antigravity.dispatch_event(
                "PreToolUse",
                self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": cmd}}),
            )
            self.assertEqual(ag_out["decision"], "deny", "Antigravity must deny: {!r}".format(cmd))
            canon_out = goal_bridge.check_tool(
                {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": self.cid},
                self.root,
                self.cid,
            )
            self.assertIsNotNone(canon_out, "Canonical Bash must deny: {!r}".format(cmd))
            self.assertEqual(canon_out["hookSpecificOutput"]["permissionDecision"], "deny", cmd)

        allowed_cmds = [
            "git status",
            "git -C analysis status",
            "hooks/ll goal status",
            "hooks/ll mode status",
            "hooks/ll mode preview",
            "hooks/ll handoff status",
            "hooks/ll where",
            "cat analysis/de/fit.py | head -n 5",
            'grep ">" file.txt',
        ]
        for cmd in allowed_cmds:
            ag_out = antigravity.dispatch_event(
                "PreToolUse",
                self.base_event(toolCall={"name": "run_command", "args": {"CommandLine": cmd}}),
            )
            self.assertEqual(ag_out["decision"], "allow", "Antigravity must allow: {!r}".format(cmd))
            self.assertIsNone(
                goal_bridge.check_tool(
                    {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": self.cid},
                    self.root,
                    self.cid,
                ),
                "Canonical Bash must allow: {!r}".format(cmd),
            )

        # Canonical non-Bash tools across Claude/Codex/OpenCode hosts.
        for tool_name, tool_input in (
            ("Write", {"file_path": os.path.join(self.root, "fit.py")}),
            ("Edit", {"file_path": os.path.join(self.root, "fit.py")}),
            ("MultiEdit", {"file_path": os.path.join(self.root, "fit.py")}),
            ("NotebookEdit", {"notebook_path": os.path.join(self.root, "nb.ipynb")}),
            ("apply_patch", {"command": "*** Update File: fit.py\n"}),
        ):
            res = goal_bridge.check_tool({"tool_name": tool_name, "tool_input": tool_input}, self.root, self.cid)
            self.assertIsNotNone(res, tool_name)
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "deny", tool_name)

        self.assertIsNone(
            goal_bridge.check_tool({"tool_name": "Read", "tool_input": {"file_path": "fit.py"}}, self.root, self.cid)
        )
        self.assertIsNone(
            goal_bridge.check_tool(
                {"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.root, "HANDOFF.md")}},
                self.root,
                self.cid,
            )
        )

    def test_check_chained_breakpoint_enforce_and_shadow(self):
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"autonomy": "supervised", "enforcement": "enforce", "breakpoints": {"between_steps": ["02_fit"]}}),
        )
        chained_cmds = [
            "python3 02_fit.py && python3 03_plot.py",
            "python3 02_fit.py; Rscript 03_plot.R",
            "python3 01_prep.py && python3 02_fit.py && python3 03_plot.py",
            "bash -c 'python3 02_fit.py && python3 03_plot.py'",
        ]
        for cmd in chained_cmds:
            ev = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.root}
            res = goal_bridge.check_chained_breakpoint(self.root, ev)
            self.assertIsNotNone(res, "Must deny chained command: {!r}".format(cmd))
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "deny", cmd)
            self.assertIn("02_fit", res["hookSpecificOutput"]["permissionDecisionReason"])

        safe_cmds = [
            "python3 02_fit.py",
            "python3 01_prep.py && python3 02_fit.py",
            "python3 02_fit.py && echo done",
            "bash -c 'python3 02_fit.py'",
            "cat 02_fit.py && python3 03_plot.py",
        ]
        for cmd in safe_cmds:
            ev = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.root}
            self.assertIsNone(goal_bridge.check_chained_breakpoint(self.root, ev), "Must allow: {!r}".format(cmd))

        # Non-Bash tools are ignored.
        self.assertIsNone(
            goal_bridge.check_chained_breakpoint(
                self.root,
                {"tool_name": "Edit", "tool_input": {"file_path": "02_fit.py"}, "cwd": self.root},
            )
        )

        # Shadow mode emits advisory notice without permissionDecision=deny.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"autonomy": "supervised", "enforcement": "shadow", "breakpoints": {"between_steps": ["02_fit"]}}),
        )
        shadow_res = goal_bridge.check_chained_breakpoint(
            self.root,
            {"tool_name": "Bash", "tool_input": {"command": "python3 02_fit.py && python3 03_plot.py"}, "cwd": self.root},
        )
        self.assertIsInstance(shadow_res, dict)
        self.assertIn("shadow", shadow_res.get("systemMessage", ""))
        self.assertNotIn("permissionDecision", shadow_res.get("hookSpecificOutput", {}))


if __name__ == "__main__":
    unittest.main()
