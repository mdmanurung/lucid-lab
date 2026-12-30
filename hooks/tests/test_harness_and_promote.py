"""Unit and integration tests for PR 2: Mindful Flight Controller (`hooks/harness.py`),
all-mode decision/improvisation/drift logging (`decision_log.py`), `verify promote`,
and `/lucid-lab:explore` router contract.

Run: hooks/llpy hooks/tests/test_harness_and_promote.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS)
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
sys.dont_write_bytecode = True

import antigravity  # noqa: E402
import gate  # noqa: E402
import goal_bridge  # noqa: E402
import guardrails  # noqa: E402
import harness  # noqa: E402
import mode  # noqa: E402
import runtime  # noqa: E402

DECISION_LOG_SCRIPT = os.path.join(REPO, "skills", "verify", "scripts", "decision_log.py")
VERIFY_SCRIPT = os.path.join(REPO, "skills", "verify", "scripts", "verify.py")


class HarnessAndPromoteTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="ll-pr2-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"), exist_ok=True)
        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True}))
        self.write("analysis/demo/code/01_prep.py", "print('prep')\n")
        self.write("analysis/demo/code/02_qc.py", "print('qc')\n")
        self.write("analysis/other/code/99_other.py", "print('other')\n")
        self.sid = "sess-harness-1"

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def prompt(self, text, sid=None, host="antigravity"):
        return gate.handle_event("prompt", {"cwd": self.root, "session_id": sid or self.sid, "prompt": text, "host": host}, self.root)

    def approve_demo_plan(self):
        plan_text = (
            "## Plan\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/demo/code/01_prep.py` | log1p | user | n=10 |\n"
            "| 2 | Run `analysis/demo/code/02_qc.py` | mad=3 | user | plot |\n\n"
            "Plan status: READY"
        )
        gate.handle_event("stop", {"cwd": self.root, "session_id": self.sid, "last_assistant_message": plan_text}, self.root)
        self.prompt("approve")
        with open(os.path.join(self.root, ".lucid-lab", "pending", gate.safe_session(self.sid) + ".json"), encoding="utf-8") as handle:
            return json.load(handle)[-1]["hash"]

    def ag_tool(self, name, args, sid=None, step_idx=1):
        return {
            "conversationId": sid or self.sid,
            "cwd": self.root,
            "stepIdx": step_idx,
            "toolCall": {"id": "call-{}".format(step_idx), "name": name, "args": args},
        }

    # --- 1. Harness profiles, write_scope, shadow vs enforce ---

    def test_harness_profiles_write_scope_and_shadow_mode(self):
        # Default standard profile: write_scope is off -> edit anywhere allowed.
        ev_other = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_name": "Edit",
            "tool_input": {"file_path": os.path.join(self.root, "analysis/other/code/99_other.py")},
        }
        self.assertIsNone(harness.check_write_scope(self.root, ev_other))

        # Switch to `airlock` profile (write_scope=plan) + approve demo plan.
        self.approve_demo_plan()
        self.write(".lucid-lab/harness.json", json.dumps({"profile": "airlock", "enforcement": "enforce"}))

        # Writing approved script passes; writing outside plan is denied!
        ev_ok = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_name": "Edit",
            "tool_input": {"file_path": os.path.join(self.root, "analysis/demo/code/01_prep.py")},
        }
        self.assertIsNone(harness.check_write_scope(self.root, ev_ok))
        denied = harness.check_write_scope(self.root, ev_other)
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")

        # Decision log and HANDOFF.md are ALWAYS exempt from write_scope.
        ev_dec = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_name": "Write",
            "tool_input": {"file_path": os.path.join(self.root, "analysis/demo/logs/decisions.tsv")},
        }
        self.assertIsNone(harness.check_write_scope(self.root, ev_dec))

        # Shadow mode: returns advisory warning without denying!
        self.write(".lucid-lab/harness.json", json.dumps({"profile": "airlock", "enforcement": "shadow"}))
        shadow = harness.check_write_scope(self.root, ev_other)
        self.assertNotIn("permissionDecision", shadow.get("hookSpecificOutput") or {})
        self.assertIn("harness shadow", shadow["systemMessage"])

        # In `mode explore`, write_scope is disabled completely!
        self.write(".lucid-lab/harness.json", json.dumps({"profile": "airlock", "enforcement": "enforce"}))
        self.prompt("mode explore")
        self.assertIsNone(harness.check_write_scope(self.root, ev_other))

    # --- 2. Subagent flight envelope: preamble overwrite, spawn budget, depth, cross-vendor judge ---

    def test_spawn_envelope_preamble_budget_depth_and_cross_vendor(self):
        self.approve_demo_plan()
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({
                "profile": "supervised",
                "enforcement": "enforce",
                "parent_model": "gemini-4-neon-xhigh",
                "spawns": {
                    "max_workers_per_turn": 2,
                    "max_total_spawns": 3,
                    "max_depth": 1,
                    "inject_preamble": True,
                    "worker_rules_file": ".lucid-lab/worker-rules.md",
                    "require_cross_vendor_judge": True,
                },
            }),
        )

        # Single worker gets Mindful preamble mechanically injected via `overwrite.brief`!
        ok = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "researcher", "workspace": "inherit", "brief": "Audit X"}),
            self.root,
        )
        self.assertEqual(ok["decision"], "allow")
        self.assertIn("[MINDFUL HARNESS", ok["overwrite"]["brief"])
        self.assertIn("hooks/ll decide", ok["overwrite"]["brief"])
        self.assertIn(".lucid-lab/worker-rules.md", ok["overwrite"]["brief"])
        self.assertTrue(ok["overwrite"]["brief"].endswith("Audit X"))

        # Exceeding max_workers_per_turn (3 > 2) is denied!
        too_many = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "w", "n": 3, "workspace": "inherit", "brief": "Work"}),
            self.root,
        )
        self.assertEqual(too_many["decision"], "deny")
        self.assertIn("max_workers_per_turn", too_many["reason"])

        # Same-vendor judge (`gemini-*` vs parent `gemini-4-neon-xhigh`) is denied; cross-vendor (`claude-opus-4`) passes!
        same_v = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "arena-judge", "model": "gemini-2.5-pro", "workspace": "inherit", "brief": "Judge"}),
            self.root,
        )
        self.assertEqual(same_v["decision"], "deny")
        self.assertIn("cross-vendor", same_v["reason"])

        diff_v = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "arena-judge", "model": "claude-opus-4", "workspace": "inherit", "brief": "Judge"}),
            self.root,
        )
        self.assertEqual(diff_v["decision"], "allow")

        # Nested child depth >= max_depth (1) is denied!
        child_id = "33333333-3333-3333-3333-333333333333"
        guardrails.handle_event(
            "post",
            self.ag_tool("swarm", {"action": "add", "name": "researcher", "workspace": "inherit"}, step_idx=2),
            self.root,
            records=[{"step_index": 2, "status": "DONE", "content": "id=" + child_id}],
        )
        nested = guardrails.handle_event(
            "tool",
            self.ag_tool("invoke_subagent", {"TypeName": "research", "Role": "sub", "Prompt": "dig"}, sid=child_id),
            self.root,
        )
        self.assertEqual(nested["decision"], "deny")
        self.assertIn("max_depth", nested["reason"])

    # --- 3. Step breakpoints + `mode preview` ---

    def test_step_breakpoint_and_mode_preview(self):
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"profile": "supervised", "breakpoints": {"between_steps": ["02_qc"]}}),
        )
        # `mode preview` renders deterministic preflight table.
        prev = self.prompt("mode preview")
        self.assertEqual(prev["decision"], "block")
        self.assertIn("profile=supervised", prev["reason"])
        self.assertIn("02_qc", prev["reason"])
        self.assertIn("inject_preamble=on", prev["reason"])

        # Completing `02_qc.py` arms a STEP_BREAKPOINT pause in goal_bridge.
        note = goal_bridge.post_tool(
            self.ag_tool("run_command", {"CommandLine": "python3 analysis/demo/code/02_qc.py"}),
            self.root,
            self.sid,
        )
        self.assertIn("STEP_BREAKPOINT", goal_bridge.load_goal(self.root, self.sid)["pause_reason"])
        self.assertIn("02_qc", note)

    # --- 4. Decision log: explore pilots, improvisations, drift, formula-injection quoting ---

    def test_decision_log_pilots_improvisations_drift_and_formula_safety(self):
        log_path = os.path.join(self.root, "analysis/demo/logs/decisions.tsv")

        # Formula injection quoting preserves negative numbers while quoting =, +, @, non-numeric -.
        proc = subprocess.run(
            [
                sys.executable,
                DECISION_LOG_SCRIPT,
                "--mode",
                "explore",
                "--episode",
                "exp-20261230-abc123",
                "--pilot",
                "--figure",
                "outputs/pilot_qc.png",
                log_path,
                "pilot_norm",
                "=CMD|test",
                "pilot showed lower variance",
                "analysis/demo/code/01_prep.py:L10",
                "-0.42",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        # Log an improvisation and an agreement drift.
        proc2 = subprocess.run(
            [
                sys.executable,
                DECISION_LOG_SCRIPT,
                "--mode",
                "explore",
                "--episode",
                "exp-20261230-abc123",
                "--improvised",
                log_path,
                "02_qc",
                "Switched solver to lbfgs",
                "default solver failed to converge on pilot slice",
                "logs/pilot.log",
                "converged",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)

        proc3 = subprocess.run(
            [
                sys.executable,
                DECISION_LOG_SCRIPT,
                "--mode",
                "explore",
                "--episode",
                "exp-20261230-abc123",
                "--drift-from",
                ".living/decisions.md#D3",
                log_path,
                "02_qc",
                "Raised mito cutoff from 10% to 15%",
                "pilot showed myeloid cells sit at 12-14% mito",
                "outputs/pilot_mito.png",
                "retained myeloid cluster",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc3.returncode, 0, proc3.stderr)

        with open(log_path, encoding="utf-8") as handle:
            rows = [line.rstrip("\n").split("\t") for line in handle]
        self.assertEqual(rows[0], ["ts", "phase", "decision", "why", "evidence", "result", "plan_row", "source"])
        # Formula quoted; negative float preserved; figure pointer attached; episode plan_row filled!
        self.assertEqual(rows[1][2], "'=CMD|test")
        self.assertEqual(rows[1][5], "-0.42")
        self.assertIn("figure:outputs/pilot_qc.png", rows[1][4])
        self.assertEqual(rows[1][6], "explore:exp-20261230-abc123")
        self.assertEqual(rows[1][7], "explore-pilot")
        self.assertTrue(rows[2][7].startswith("improvised:"))
        self.assertIn("[drift from .living/decisions.md#D3]", rows[3][3])
        self.assertTrue(rows[3][7].startswith("drift:"))

    # --- 5. `verify promote` anti-laundering Promotion Brief ---

    def test_verify_promote_computes_denominator_pilots_and_drifts(self):
        # Run 2 explore executions in one episode, log 1 pilot + 1 drift, then run `verify promote`.
        self.prompt("mode explore")
        ep = mode.resolve(self.root, self.sid)["episode_id"]
        for script in ("analysis/demo/code/01_prep.py", "analysis/demo/code/02_qc.py"):
            gate.handle_event("tool", {"cwd": self.root, "session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "python3 " + script}}, self.root)
            gate.handle_event("post", {"cwd": self.root, "session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": "python3 " + script}, "tool_response": {"exit_code": 0}}, self.root)

        log_path = os.path.join(self.root, "analysis/demo/logs/decisions.tsv")
        subprocess.run(
            [sys.executable, DECISION_LOG_SCRIPT, "--mode", "explore", "--episode", ep, "--pilot", log_path,
             "pilot", "Use scran normalization", "pilot reduced batch CV by 30%", "code/01_prep.py", "cv=0.12"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [sys.executable, DECISION_LOG_SCRIPT, "--mode", "explore", "--episode", ep, "--drift-from", "plan-v1", log_path,
             "qc", "Drop donor D7", "pilot showed 92% ambient RNA", "code/02_qc.py", "dropped"],
            check=True,
            capture_output=True,
        )

        proc_json = subprocess.run(
            [sys.executable, VERIFY_SCRIPT, "--repo", self.root, "promote", ep, "--json"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
        data = json.loads(proc_json.stdout)
        self.assertEqual(data["episode_id"], ep)
        self.assertEqual(data["denominator"]["explore_runs"], 2)
        self.assertEqual(data["denominator"]["pilot_experiments"], 1)
        self.assertEqual(data["denominator"]["agreement_drifts"], 1)
        self.assertEqual(data["denominator"]["unlogged_runs"], 0)

        proc_md = subprocess.run(
            [sys.executable, VERIFY_SCRIPT, "--repo", self.root, "promote", ep],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_md.returncode, 0, proc_md.stderr)
        self.assertIn("Exploration Denominator", proc_md.stdout)
        self.assertIn("Improvisations & Agreement Drifts", proc_md.stdout)
        self.assertIn("Exploratory / hypothesis-generating", proc_md.stdout)

    # --- 6. Explore & Mindful mode-switch additionalContext includes pilot/record/finish contract ---

    def test_mode_switch_context_instills_pilots_and_no_silent_drift(self):
        exp = self.prompt("mode explore")
        ctx = exp["hookSpecificOutput"]["additionalContext"]
        self.assertIn("pilot", ctx.lower())
        self.assertIn("hooks/ll decide", ctx)
        self.assertIn("prioritize finishing", ctx.lower())

        mind = self.prompt("mode mindful")
        mctx = mind["hookSpecificOutput"]["additionalContext"]
        self.assertIn("never make impactful decisions or drift", mctx.lower())
        self.assertIn("hooks/ll decide", mctx)


if __name__ == "__main__":
    unittest.main()
