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
        self.assertIn("autonomy=supervised", prev["reason"])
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

    # --- 7. Autonomy rename, profile alias, and load_harness error paths ---

    def test_autonomy_rename_profile_alias_and_load_harness_errors(self):
        self.assertEqual(harness.VALID_AUTONOMY, ("default", "supervised", "airlock"))
        self.assertEqual(harness.AUTONOMY_ALIASES, {"standard": "default"})
        self.assertIn("default", harness.PROFILES)
        self.assertIn("standard", harness.PROFILES)

        # Legacy `profile: "standard"` normalizes to `autonomy: "default"` with compat mirror `profile: "standard"`.
        self.write(".lucid-lab/harness.json", json.dumps({"profile": "standard"}))
        doc, err = harness.load_harness(self.root)
        self.assertIsNone(err)
        self.assertEqual(doc["autonomy"], "default")
        self.assertEqual(doc["profile"], "standard")

        # Canonical `autonomy: "airlock"` mirrors `profile: "airlock"`.
        self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "airlock"}))
        doc2, err2 = harness.load_harness(self.root)
        self.assertIsNone(err2)
        self.assertEqual(doc2["autonomy"], "airlock")
        self.assertEqual(doc2["profile"], "airlock")
        self.assertEqual(doc2["write_scope"]["mode"], "plan")

        # Error paths fail open with explicit error strings.
        for bad_raw, expected_sub in (
            ("{not valid json", "could not read"),
            ("[]", "JSON object"),
            (json.dumps({"autonomy": "rogue"}), "invalid autonomy"),
            (json.dumps({"profile": "rogue"}), "invalid profile"),
            (json.dumps({"autonomy": "supervised", "enforcement": "strict"}), "invalid enforcement"),
            (json.dumps({"write_scope": {"mode": "everywhere"}}), "invalid write_scope.mode"),
            (json.dumps({"spawns": {"max_total_spawns": -1, "max_depth": True, "inject_preamble": "yes"}}), "invalid spawns"),
            (json.dumps({"write_scope": "bad", "spawns": "bad", "breakpoints": "bad"}), "must be an object"),
        ):
            self.write(".lucid-lab/harness.json", bad_raw)
            d, e = harness.load_harness(self.root)
            self.assertIsNotNone(e, bad_raw)
            self.assertIn(expected_sub, e, bad_raw)
            self.assertEqual(d["schema"], harness.SCHEMA)

    # --- 8. Reconciled write_scope exemptions, outside-repo denial, and airlock/supervised pins ---

    def test_harness_write_scope_exemptions_outside_repo_and_airlock_pins(self):
        self.write("data/metadata/samples.tsv", "id\tsample\n1\tA\n")
        self.write("tests/test_helper.py", "assert True\n")
        self.write("tests/test_val.py", "assert 1 == 1\n")
        self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "supervised", "enforcement": "enforce"}))

        def edit_ev(path):
            return {"cwd": self.root, "session_id": self.sid, "tool_name": "Edit", "tool_input": {"file_path": path}}

        # Supervised (no active plan): .living/, plans/, */plans/, _explore/, and unpinned tests/ are allowed!
        for allowed in (
            ".living/decisions.md",
            "plans/roadmap.md",
            "analysis/demo/plans/plan.md",
            "_explore/pilot.py",
            "tests/test_helper.py",
            "analysis/demo/tests/test_helper.py",
        ):
            self.assertIsNone(harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, allowed))), allowed)

        # Denied in supervised: other analysis code, data/metadata/, outside-repo absolute/relative/symlink!
        outside_dir = os.path.realpath(tempfile.mkdtemp(prefix="ll-outside-"))
        self.addCleanup(shutil.rmtree, outside_dir, True)
        outside_file = os.path.join(outside_dir, "escape.py")
        link_path = os.path.join(self.root, "analysis/demo/escape_link.py")
        os.symlink(outside_file, link_path)

        for denied_path in (
            os.path.join(self.root, "analysis/other/code/99_other.py"),
            os.path.join(self.root, "data/metadata/samples.tsv"),
            outside_file,
            os.path.join(self.root, "..", "escape_rel.py"),
            link_path,
        ):
            res = harness.check_write_scope(self.root, edit_ev(denied_path))
            self.assertIsNotNone(res, denied_path)
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "deny", denied_path)

        # Explicit absolute allow_globs permits that specific outside-repo directory only.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({
                "autonomy": "supervised",
                "write_scope": {"mode": "analysis", "allow_globs": [outside_dir + "/**"], "deny_globs": ["tests/test_helper.py"]},
            }),
        )
        self.assertIsNone(harness.check_write_scope(self.root, edit_ev(outside_file)))
        # deny_globs overrides supervised unpinned tests/**!
        denied_test = harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, "tests/test_helper.py")))
        self.assertEqual(denied_test["hookSpecificOutput"]["permissionDecision"], "deny")

        # Approve a plan with a validation-bindings block pinning `tests/test_val.py`.
        plan_with_val = (
            "## Plan\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/demo/code/01_prep.py` | log1p | user | `tests/test_val.py` |\n\n"
            '<!-- validation-bindings {"version": 1, "checks": [{"id": "V1", "plan_row": "1", "required": true, '
            '"defined_by": "researcher-approved", "test_paths": ["tests/test_val.py"], '
            '"invocation": ["python3", "tests/test_val.py"], "evidence_path": "analysis/demo/outputs/v1.json"}]} -->\n\n'
            "Plan status: READY"
        )
        gate.handle_event("stop", {"cwd": self.root, "session_id": self.sid, "last_assistant_message": plan_with_val}, self.root)
        self.prompt("approve")

        # Supervised denies pinned `tests/test_val.py` while still allowing unpinned `tests/test_helper.py`!
        self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "supervised", "enforcement": "enforce"}))
        pinned_sup = harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, "tests/test_val.py")))
        self.assertEqual(pinned_sup["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("pinned", pinned_sup["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, "tests/test_helper.py"))))

        # Airlock denies pinned `tests/test_val.py`, unpinned `tests/test_helper.py`, AND `data/metadata/samples.tsv`!
        self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "airlock", "enforcement": "enforce"}))
        for p in ("tests/test_val.py", "tests/test_helper.py", "data/metadata/samples.tsv"):
            r = harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, p)))
            self.assertEqual(r["hookSpecificOutput"]["permissionDecision"], "deny", p)
        # Approved script still passes in airlock!
        self.assertIsNone(harness.check_write_scope(self.root, edit_ev(os.path.join(self.root, "analysis/demo/code/01_prep.py"))))

    # --- 9. Fail-closed cross-vendor judge (all 4 holes + swarm model + run_workflow) ---

    def test_require_cross_vendor_judge_all_four_holes_model_switch_and_workflow(self):
        from unittest import mock

        self.approve_demo_plan()
        clean_env = {k: "" for k in harness.PARENT_MODEL_ENVS}

        with mock.patch.dict(os.environ, clean_env, clear=False):
            # Hole 1: parent_model unset + require_cross_vendor_judge=true -> fail-closed deny!
            self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "supervised", "enforcement": "enforce"}))
            no_parent = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "add", "name": "arena-judge", "model": "claude-opus-4", "workspace": "inherit", "brief": "Judge"}),
                self.root,
            )
            self.assertEqual(no_parent["decision"], "deny")
            self.assertIn("parent_model is unresolved", no_parent["reason"])

            # Preview warns loudly when parent_model is unset and cross-vendor judge is enabled!
            prev = harness.format_preview(self.root, self.sid)
            self.assertIn("WARNING:", prev)
            self.assertIn("parent_model is unset", prev)

            # Shadow mode emits advisory warning without denying.
            self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "supervised", "enforcement": "shadow"}))
            state = {}
            sh_res = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "add", "name": "arena-judge", "workspace": "inherit", "brief": "Judge"}),
                self.root,
                state=state,
            )
            self.assertEqual(sh_res["decision"], "allow")
            self.assertTrue(any("harness shadow" in n["system"] for n in state.get("queued_notices", [])))

            # Fallback parent_model resolution: models.json default_model -> env -> harness.json.
            self.write(".lucid-lab/harness.json", json.dumps({"autonomy": "supervised", "enforcement": "enforce"}))
            self.write(".lucid-lab/models.json", json.dumps({"default_model": "gemini-2.5-pro"}))
            self.assertEqual(harness.resolve_parent_model(self.root), ("gemini-2.5-pro", "models.json"))

            with mock.patch.dict(os.environ, {"LL_PARENT_MODEL": "claude-opus-4"}):
                self.assertEqual(harness.resolve_parent_model(self.root), ("claude-opus-4", "env:LL_PARENT_MODEL"))

            # Pin parent_model=gemini-2.5-pro in harness.json and test holes 2, 3, 4 + expanded roles!
            self.write(
                ".lucid-lab/harness.json",
                json.dumps({"autonomy": "supervised", "enforcement": "enforce", "parent_model": "gemini-2.5-pro"}),
            )
            # Hole 2: omitted model (and model="inherit") on judge/verifier/critic/eval -> deny.
            for role in ("arena-judge", "verifier", "method-critic", "eval-check"):
                omit = guardrails.handle_event(
                    "tool",
                    self.ag_tool("swarm", {"action": "add", "name": role, "workspace": "inherit", "brief": "Check"}),
                    self.root,
                )
                self.assertEqual(omit["decision"], "deny", role)
                self.assertIn("omitted model", omit["reason"], role)

            # Hole 3: unrecognized child model vendor -> deny.
            unknown_v = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "add", "name": "verifier", "model": "mystery-model-9", "workspace": "inherit", "brief": "Check"}),
                self.root,
            )
            self.assertEqual(unknown_v["decision"], "deny")
            self.assertIn("unrecognized vendor", unknown_v["reason"])

            # Hole 4: same vendor -> deny; cross-vendor -> allow.
            same_v = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "add", "name": "critic", "model": "gemini-2.5-flash", "workspace": "inherit", "brief": "Check"}),
                self.root,
            )
            self.assertEqual(same_v["decision"], "deny")
            cross_v = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "add", "name": "critic", "model": "claude-opus-4", "workspace": "inherit", "brief": "Check"}),
                self.root,
            )
            self.assertEqual(cross_v["decision"], "allow")

            # `swarm(action="model")` checks judge name AND `name="all"` against active judges!
            sw_same = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "model", "name": "arena-judge", "model": "gemini-2.5-pro"}),
                self.root,
            )
            self.assertEqual(sw_same["decision"], "deny")
            sw_diff = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "model", "name": "arena-judge", "model": "claude-opus-4"}),
                self.root,
            )
            self.assertEqual(sw_diff["decision"], "allow")

            # Record active judge worker in spawns.jsonl, then test `swarm(action="model", name="all", ...)`.
            guardrails.handle_event(
                "post",
                self.ag_tool("swarm", {"action": "add", "name": "arena-judge", "workspace": "inherit"}, step_idx=30),
                self.root,
                records=[{"step_index": 30, "status": "DONE", "content": "id=44444444-4444-4444-4444-444444444444"}],
            )
            sw_all_same = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "model", "name": "all", "model": "gemini-2.5-pro"}),
                self.root,
            )
            self.assertEqual(sw_all_same["decision"], "deny")
            sw_all_diff = guardrails.handle_event(
                "tool",
                self.ag_tool("swarm", {"action": "model", "name": "all", "model": "gpt-5"}),
                self.root,
            )
            self.assertEqual(sw_all_diff["decision"], "allow")

            # `run_workflow`: **kwargs, aliased `f = agent`, omitted model, and same-vendor judge denied; cross-vendor allowed!
            for bad_wf in (
                'await agent("judge", **opts)',
                'f = agent\nawait f("check", {"type": "string"}, role="verifier")',
                'from wf import agent as run_ag\nawait run_ag("check", {"type": "string"}, role="critic", model="gemini-2.5-pro")',
            ):
                wf_res = guardrails.handle_event(
                    "tool",
                    self.ag_tool("run_workflow", {"Description": "wf", "Script": bad_wf}),
                    self.root,
                )
                self.assertEqual(wf_res["decision"], "deny", bad_wf)

            ok_wf = 'await agent("check", {"type": "string"}, role="judge", model="claude-opus-4")'
            self.assertEqual(
                guardrails.handle_event(
                    "tool",
                    self.ag_tool("run_workflow", {"Description": "wf", "Script": ok_wf}),
                    self.root,
                )["decision"],
                "allow",
            )

    # --- 10. max_total_spawns parallel reservations, case-insensitive parent_cid, and worktree max_depth ---

    def test_max_total_spawns_reservations_and_worktree_max_depth(self):
        self.approve_demo_plan()
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({
                "autonomy": "airlock",
                "enforcement": "enforce",
                "parent_model": "gemini-2.5-pro",
                "spawns": {
                    "max_workers_per_turn": 4,
                    "max_total_spawns": 3,
                    "max_depth": 1,
                    "inject_preamble": False,
                    "require_cross_vendor_judge": False,
                },
            }),
        )

        # Two parallel PreToolUse calls before PostToolUse: call-1 (n=2) reserves 2, call-2 (n=2) exceeds 3 -> denied!
        r1 = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "w", "n": 2, "workspace": "inherit", "brief": "A"}, step_idx=1),
            self.root,
        )
        self.assertEqual(r1["decision"], "allow")
        res_file = os.path.join(self.root, ".lucid-lab", "spawn-reservations.jsonl")
        self.assertTrue(os.path.isfile(res_file))
        with open(res_file, encoding="utf-8") as handle:
            res_text = handle.read()
        self.assertNotRegex(res_text, r"lucid-lab\.[a-z0-9_-]+\.v[0-9]+")

        r2 = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "w2", "n": 2, "workspace": "inherit", "brief": "B"}, step_idx=2),
            self.root,
        )
        self.assertEqual(r2["decision"], "deny")
        self.assertIn("max_total_spawns", r2["reason"])

        # Commit call-1 in spawns.jsonl with UPPERCASE parent_conversation_id -> supersedes reservation (no double count!).
        guardrails.handle_event(
            "post",
            self.ag_tool("swarm", {"action": "add", "name": "w", "n": 2, "workspace": "inherit"}, sid=self.sid.upper(), step_idx=1),
            self.root,
            records=[{"step_index": 1, "status": "DONE", "content": "id=55555555-5555-5555-5555-555555555555"}],
        )
        r3 = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "w3", "workspace": "inherit", "brief": "C"}, step_idx=3),
            self.root,
        )
        self.assertEqual(r3["decision"], "allow")  # 2 committed + 1 new == 3 <= 3
        r4 = guardrails.handle_event(
            "tool",
            self.ag_tool("swarm", {"action": "add", "name": "w4", "workspace": "inherit", "brief": "D"}, step_idx=4),
            self.root,
        )
        self.assertEqual(r4["decision"], "deny")  # 2 committed + 1 reserved + 1 new == 4 > 3

        # Worktree max_depth: child running in a git worktree sees parent's spawns.jsonl in common root!
        env = dict(
            os.environ,
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@e",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@e",
        )
        subprocess.run(["git", "init", "-q", self.root], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "add", "analysis"], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "init"], check=True, env=env)
        wt_parent = tempfile.mkdtemp(prefix="ll-wt-depth-")
        self.addCleanup(shutil.rmtree, wt_parent, True)
        wt = os.path.join(wt_parent, "child-wt")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "exp/child", wt], check=True, env=env)
        os.makedirs(os.path.join(wt, ".lucid-lab"), exist_ok=True)
        shutil.copy2(os.path.join(self.root, ".lucid-lab", "gate.json"), os.path.join(wt, ".lucid-lab", "gate.json"))
        shutil.copy2(os.path.join(self.root, ".lucid-lab", "harness.json"), os.path.join(wt, ".lucid-lab", "harness.json"))

        child_cid = "55555555-5555-5555-5555-555555555555"
        wt_dec, _ow, _sn = harness.check_spawn_envelope(
            "invoke_subagent",
            {"TypeName": "research", "Role": "sub", "Prompt": "dig"},
            wt,
            child_cid,
        )
        self.assertIsNotNone(wt_dec)
        self.assertEqual(wt_dec["decision"], "deny")
        self.assertIn("max_depth", wt_dec["reason"])

    # --- 11. format_preview safe pre-init (zero disk writes) ---

    def test_format_preview_safe_pre_init_zero_disk_writes(self):
        empty = tempfile.mkdtemp(prefix="ll-preinit-")
        self.addCleanup(shutil.rmtree, empty, True)
        out = harness.format_preview(empty, session_id="s-preinit")
        self.assertIn("not initialized", out)
        self.assertIn("autonomy=default", out)
        self.assertEqual(os.listdir(empty), [])

    # --- 12. Deferred PreToolUse commit ordering (no state mutation on downstream deny) ---

    def test_pretooluse_commit_ordering_no_state_mutation_on_downstream_deny(self):
        from unittest import mock

        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True, "max_runs_per_approval": 1}))
        self.write("data/raw/counts.csv", "a,b\n1,2\n")
        self.approve_demo_plan()
        # Edit the approved script so an allowed run would also record a repin in `.lucid-lab/repins/`.
        self.write("analysis/demo/code/01_prep.py", "print('prep v2')\n")

        launches_dir = os.path.join(self.root, ".lucid-lab", "launches")
        repins_dir = os.path.join(self.root, ".lucid-lab", "repins")
        explore_log = os.path.join(self.root, ".lucid-lab", "explore.log")

        def state_counts():
            n_launch = len(os.listdir(launches_dir)) if os.path.isdir(launches_dir) else 0
            n_repin = len(os.listdir(repins_dir)) if os.path.isdir(repins_dir) else 0
            n_exp = 0
            if os.path.isfile(explore_log):
                with open(explore_log, encoding="utf-8") as fh:
                    n_exp = sum(1 for line in fh if line.strip())
            return n_launch, n_repin, n_exp

        # 1. Downstream `goal_bridge` pause denies inside `runtime.run_lifecycle("tool", ...)` (Claude).
        goal_bridge.pause_at_gate(self.root, self.sid, "STEP_BREAKPOINT:01_prep", label="inspect")
        bash_ev = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_use_id": "call-denied-1",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/01_prep.py"},
        }
        denied_goal = runtime.run_lifecycle("tool", bash_ev, host="claude")
        self.assertEqual(denied_goal["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(state_counts(), (0, 0, 0))

        # 2. Same downstream deny through Antigravity `dispatch_event("PreToolUse", ...)`.
        ag_denied_goal = antigravity.dispatch_event(
            "PreToolUse",
            self.ag_tool("run_command", {"CommandLine": "python3 analysis/demo/code/01_prep.py"}, step_idx=10),
        )
        self.assertEqual(ag_denied_goal["decision"], "deny")
        self.assertEqual(state_counts(), (0, 0, 0))
        goal_bridge.drop_goal(self.root, self.sid)

        # 3. Downstream `check_chained_breakpoint` denies chained command -> 0 launches/repins.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({"autonomy": "airlock", "enforcement": "enforce", "breakpoints": {"between_steps": ["01_prep"]}}),
        )
        chained_ev = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_use_id": "call-denied-2",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/01_prep.py && python3 analysis/demo/code/02_qc.py"},
        }
        denied_chain = runtime.run_lifecycle("tool", chained_ev, host="claude")
        self.assertEqual(denied_chain["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(state_counts(), (0, 0, 0))

        # 4. Downstream `guardrails` deny in Antigravity discards `after_tool` -> 0 launches/repins.
        with mock.patch.object(guardrails, "handle_event", return_value={"decision": "deny", "reason": "downstream guard"}):
            ag_denied_guard = antigravity.dispatch_event(
                "PreToolUse",
                self.ag_tool("run_command", {"CommandLine": "python3 analysis/demo/code/01_prep.py"}, step_idx=11),
            )
        self.assertEqual(ag_denied_guard["decision"], "deny")
        self.assertEqual(state_counts(), (0, 0, 0))

        # 5. Downstream `check_safety_fuse` deny in `mode explore` writes 0 explore.log / launches entries!
        self.prompt("mode explore")
        exp_fuse_ev = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_use_id": "call-denied-3",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/01_prep.py && rm -f data/raw/counts.csv"},
        }
        denied_fuse = runtime.run_lifecycle("tool", exp_fuse_ev, host="claude")
        self.assertEqual(denied_fuse["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(state_counts(), (0, 0, 0))

        # 6. Return to `mode mindful`: legitimate run succeeds because the 1-run budget was NOT consumed!
        self.prompt("mode mindful")
        ok_ev = {
            "cwd": self.root,
            "session_id": self.sid,
            "tool_use_id": "call-ok-1",
            "tool_name": "Bash",
            "tool_input": {"command": "python3 analysis/demo/code/01_prep.py"},
        }
        allowed = runtime.run_lifecycle("tool", ok_ev, host="claude") or {}
        self.assertNotEqual((allowed.get("hookSpecificOutput") or {}).get("permissionDecision"), "deny")
        n_launch, n_repin, n_exp = state_counts()
        self.assertEqual(n_launch, 1)
        self.assertEqual(n_repin, 1)
        self.assertEqual(n_exp, 0)

        # And now a 2nd run IS capped by `max_runs_per_approval: 1`!
        capped = runtime.run_lifecycle("tool", dict(ok_ev, tool_use_id="call-cap-2"), host="claude")
        self.assertEqual(capped["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("max_runs_per_approval", capped["hookSpecificOutput"]["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
