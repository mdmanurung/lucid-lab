"""Tests for Tier B3 (pixi run tasks, approve resume, compound sbatch loop hint)
and Tier B2 (unified runtime living hooks, shared watchdog/re-exec helpers, OpenCode --all).

Run: python3.12 hooks/tests/test_gate_b2_b3.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)

import antigravity  # noqa: E402
import gate  # noqa: E402
import gate_run  # noqa: E402
import runtime  # noqa: E402


PLAN_X = "## Plan\n| 1 | run `analysis/x.py` | repo | check |\n\nPlan status: READY"


class GateRepoBase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ll-b2b3-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        self.write("analysis/x.py", "print(1)\n")
        self.write("analysis/prep.py", "print(0)\n")

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def hook(self, action, session_id="s1", **payload):
        event = dict(payload, cwd=payload.get("cwd", self.root), session_id=session_id)
        return gate.handle_event(action, event, self.root)

    def approve(self, plan=PLAN_X, session_id="s1"):
        stop_reply = self.hook("stop", session_id=session_id, last_assistant_message=plan)
        digest = stop_reply["systemMessage"].split("approve plan ")[1][:8]
        prompt_reply = self.hook("prompt", session_id=session_id, prompt="approve plan " + digest)
        self.assertIn("approved", prompt_reply["systemMessage"])
        return digest


class PixiRunTaskTests(GateRepoBase):
    def bash(self, cmd, session_id="s1", cwd=None):
        return self.hook("tool", session_id=session_id, cwd=cwd or self.root,
                         tool_name="Bash", tool_input={"command": cmd})

    def test_pixi_direct_command_and_flags(self):
        denied = self.bash("pixi run --frozen -e dev python analysis/x.py")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.approve()
        self.assertIsNone(self.bash("pixi run --frozen -e dev python analysis/x.py"))

    def test_pixi_simple_string_task(self):
        self.write("pixi.toml", '[tasks]\ntrain = "python analysis/x.py"\n')
        denied = self.bash("pixi run train")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("analysis/x.py", denied["hookSpecificOutput"]["permissionDecisionReason"])
        # Non-task ungated shell command still passes
        self.assertIsNone(self.bash("pixi run ls"))
        self.approve()
        self.assertIsNone(self.bash("pixi run train"))

    def test_pixi_table_task_list_cmd_and_cwd(self):
        self.write("pixi.toml", '[tasks.sub]\ncmd = ["python", "x.py"]\ncwd = "analysis"\n')
        denied = self.bash("pixi run sub")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("analysis/x.py", denied["hookSpecificOutput"]["permissionDecisionReason"])
        self.approve()
        self.assertIsNone(self.bash("pixi run sub"))

    def test_pixi_depends_on_chain(self):
        self.write(
            "pixi.toml",
            '[tasks]\nprep = "python analysis/prep.py"\n'
            'full = { cmd = "python analysis/x.py", depends-on = ["prep"] }\n',
        )
        denied = self.bash("pixi run full")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        reason = denied["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("analysis/prep.py", reason)
        self.assertIn("analysis/x.py", reason)
        self.approve(PLAN_X.replace("analysis/x.py", "analysis/prep.py` and `analysis/x.py"))
        self.assertIsNone(self.bash("pixi run full"))

    def test_pixi_environment_feature_task(self):
        self.write(
            "pixi.toml",
            '[environments]\ndev = ["dev"]\n[feature.dev.tasks]\nfit = "python analysis/x.py"\n',
        )
        denied = self.bash("pixi run -e dev fit")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.approve()
        self.assertIsNone(self.bash("pixi run -e dev fit"))

    def test_pyproject_tool_pixi_tasks(self):
        self.write("pyproject.toml", '[tool.pixi.tasks]\ntrain = "python analysis/x.py"\n')
        denied = self.bash("pixi run train")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.approve()
        self.assertIsNone(self.bash("pixi run train"))

    def test_unparseable_and_complex_pixi_tasks_are_explicit_gaps(self):
        # 1. Invalid TOML
        self.write("pixi.toml", "[tasks\nbroken = [[\n")
        denied = self.bash("pixi run train")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("explicit gap", denied["hookSpecificOutput"]["permissionDecisionReason"])

        # 2. Jinja template
        self.write("pixi.toml", '[tasks]\ntrain = "python analysis/{{ script }}.py"\n')
        denied = self.bash("pixi run train")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("Jinja", denied["hookSpecificOutput"]["permissionDecisionReason"])

        # 3. Parameterized args
        self.write("pixi.toml", '[tasks.train]\ncmd = "python analysis/x.py"\nargs = ["sample"]\n')
        denied = self.bash("pixi run train s1")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("parameterized args", denied["hookSpecificOutput"]["permissionDecisionReason"])

        # 4. Cyclic depends-on
        self.write(
            "pixi.toml",
            '[tasks]\na = { cmd = "python analysis/x.py", depends-on = ["b"] }\n'
            'b = { cmd = "python analysis/prep.py", depends-on = ["a"] }\n',
        )
        denied = self.bash("pixi run a")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("cyclic", denied["hookSpecificOutput"]["permissionDecisionReason"])

        # 5. Missing explicit manifest
        denied = self.bash("pixi run --manifest-path missing.toml train")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("manifest not found", denied["hookSpecificOutput"]["permissionDecisionReason"])


class ApproveResumeTests(GateRepoBase):
    def test_resume_rebinds_unexpired_unchanged_plan_in_new_session(self):
        self.write("data/in.csv", "a,b\n1,2\n")
        plan = PLAN_X.replace("\n\nPlan status", "\nInputs: data/in.csv\n\nPlan status")
        digest = self.approve(plan, session_id="s1")
        before = gate.read_json(os.path.join(self.root, ".lucid-lab", "approvals", digest + ".json"), {})
        orig_ts = before["approved_at"]

        # Blocked in a new session s2 before resume
        blocked = self.hook("tool", session_id="s2", tool_name="Bash", tool_input={"command": "python analysis/x.py"})
        self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny")

        # Resume in s2
        reply = self.hook("prompt", session_id="s2", prompt="approve resume " + digest)
        self.assertIn("resumed approved plan " + digest, reply["systemMessage"])

        # Now allowed in s2 without re-grilling, and original approved_at is preserved
        self.assertIsNone(
            self.hook("tool", session_id="s2", tool_name="Bash", tool_input={"command": "python analysis/x.py"})
        )
        after = gate.read_json(os.path.join(self.root, ".lucid-lab", "approvals", digest + ".json"), {})
        self.assertEqual(after["session_id"], "s2")
        self.assertEqual(after["resumed_from_session"], "s1")
        self.assertEqual(after["approved_at"], orig_ts)

        # Resuming again in the same session says already active
        again = self.hook("prompt", session_id="s2", prompt="approve resume " + digest)
        self.assertIn("already active in this session", again["systemMessage"])

    def test_resume_rejects_expired_plan(self):
        digest = self.approve(PLAN_X, session_id="s1")
        path = os.path.join(self.root, ".lucid-lab", "approvals", digest + ".json")
        rec = gate.read_json(path, {})
        rec["approved_at"] = time.time() - 48 * 3600
        gate.write_json(path, rec)

        reply = self.hook("prompt", session_id="s2", prompt="approve resume " + digest)
        self.assertIn("expired", reply["systemMessage"])
        blocked = self.hook("tool", session_id="s2", tool_name="Bash", tool_input={"command": "python analysis/x.py"})
        self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_resume_rejects_changed_pinned_inputs(self):
        self.write("data/in.csv", "a,b\n1,2\n")
        plan = PLAN_X.replace("\n\nPlan status", "\nInputs: data/in.csv\n\nPlan status")
        digest = self.approve(plan, session_id="s1")
        self.write("data/in.csv", "a,b\n1,999\n")

        reply = self.hook("prompt", session_id="s2", prompt="approve resume " + digest)
        self.assertIn("pinned inputs changed", reply["systemMessage"])
        blocked = self.hook("tool", session_id="s2", tool_name="Bash", tool_input={"command": "python analysis/x.py"})
        self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_resume_rejects_unknown_and_missing_session(self):
        reply = self.hook("prompt", session_id="s2", prompt="approve resume deadbeef")
        self.assertIn("no approved plan deadbeef", reply["systemMessage"])

        digest = self.approve(PLAN_X, session_id="s1")
        reply = self.hook("prompt", session_id="", prompt="approve resume " + digest)
        self.assertIn("no session id", reply["systemMessage"])


class CompoundSbatchLoopHintTests(GateRepoBase):
    def test_compound_sbatch_loop_deny_prints_ll_sbatch_hint(self):
        for cmd in (
            'for f in jobs/*.sh; do sbatch "$f"; done',
            'while read j; do sbatch "$j"; done < jobs.txt',
            'for i in 1 2; do sbatch --wrap="python analysis/x.py $i"; done',
        ):
            denied = self.hook("tool", tool_name="Bash", tool_input={"command": cmd})
            self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny", cmd)
            self.assertIn("ll sbatch", denied["hookSpecificOutput"]["permissionDecisionReason"], cmd)

        plain = self.hook("tool", tool_name="Bash", tool_input={"command": "sbatch job.sh"})
        self.assertEqual(plain["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertNotIn("ll sbatch", plain["hookSpecificOutput"]["permissionDecisionReason"])


class TierB2RuntimeUnificationTests(unittest.TestCase):
    def test_watchdog_and_reexec_helpers_are_shared(self):
        self.assertIs(antigravity.Overrun, gate_run.Overrun)
        self.assertIs(antigravity.safe_cwd, gate_run.safe_cwd)
        self.assertIs(antigravity.remaining_seconds, gate_run.remaining_seconds)
        gate_run.arm_watchdog("PreToolUse", limits=antigravity.LIMITS)
        try:
            self.assertGreater(gate_run.remaining_seconds(), 0)
        finally:
            gate_run.disarm_watchdog()
        self.assertEqual(gate_run.remaining_seconds(), 0)
        with mock.patch.dict(os.environ, {"LUCID_LAB_REEXEC": "1"}):
            self.assertEqual(gate_run.reexec_python312(__file__, [], ""), (False, None))
        err = gate_run.python_version_error()
        self.assertIsInstance(err, RuntimeError)
        self.assertIn("Python 3.12", str(err))

    def test_living_hook_mapping_and_host_contract(self):
        self.assertEqual(runtime._living_hooks_for("start", {}), ["mycelium-health.sh"])
        self.assertEqual(runtime._living_hooks_for("tool", {"tool_name": "Bash"}), ["mycelium-io-observer.sh"])
        self.assertEqual(
            runtime._living_hooks_for("post", {"tool_name": "Bash"}),
            ["mycelium-post-action.sh", "mycelium-data-tracker.sh"],
        )
        self.assertEqual(
            runtime._living_hooks_for("post", {"tool_name": "apply_patch"}),
            ["mycelium-activity-tracker.sh", "mycelium-io-observer.sh"],
        )
        self.assertEqual(runtime._living_hooks_for("stop", {}), ["mycelium-stop-check.sh"])
        self.assertEqual(runtime._living_hooks_for("prompt", {}), [])

        self.assertEqual(runtime._mycelium_hook_host("codex"), "codex")
        self.assertEqual(runtime._mycelium_hook_host("opencode"), "opencode")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MYCELIUM_HOOK_HOST", None)
            self.assertEqual(runtime._mycelium_hook_host("claude"), "claude")
            self.assertEqual(runtime._mycelium_hook_host(None), "claude")

    def test_living_symlink_warning_and_dispatch(self):
        warn = runtime.dispatch_living_hooks("start", {}, "/tmp", is_symlink=True, host="codex")
        self.assertIn("MYCELIUM WARNING", warn["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(runtime.dispatch_living_hooks("post", {}, "/tmp", is_symlink=True, host="codex"), {})

        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            os.makedirs(os.path.join(root, ".living"))
            called = []

            def fake_dispatch(action, norm, living_root, is_symlink=False, host=None):
                called.append((action, living_root, is_symlink, host))
                return {"systemMessage": "living-ok"}

            with mock.patch.object(runtime, "dispatch_living_hooks", side_effect=fake_dispatch):
                reply = runtime.run_lifecycle("start", {"cwd": root}, host="codex")
            self.assertEqual(len(called), 1)
            self.assertEqual(called[0][0], "start")
            self.assertEqual(os.path.realpath(called[0][1]), os.path.realpath(root))
            self.assertEqual(called[0][3], "codex")
            self.assertIn("living-ok", reply.get("systemMessage", ""))

            # Antigravity skips shell living hooks (uses antigravity_hooks.py directly)
            called.clear()
            with mock.patch.object(runtime, "dispatch_living_hooks", side_effect=fake_dispatch):
                runtime.run_lifecycle("start", {"cwd": root}, host="antigravity")
            self.assertEqual(called, [])

    def test_opencode_index_routes_through_unified_all_hooks(self):
        with open(os.path.join(REPO, "opencode", "index.js"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('"--all", "--host", "opencode"', src)
        self.assertIn('LL_ALL_HOOKS: "1"', src)
        self.assertNotIn("loopPaths", src)
        self.assertNotIn("companionPaths", src)

    def test_opencode_gate_run_all_handles_gate_and_loop_guard(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q", "-b", "exp/a"], cwd=root, check=True)
            os.makedirs(os.path.join(root, ".lucid-lab"))
            with open(os.path.join(root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
                json.dump({"loops": "block"}, fh)
            os.makedirs(os.path.join(root, "analysis", "demo", "plans"))
            events = [
                {"ev": "add", "node": "a", "branch": "exp/a", "parent": None,
                 "run_cmd": "python code/run.py", "repair_cap": 2, "stop_after": 3},
                {"ev": "run", "node": "a", "exit": 0},
                {"ev": "answer", "node": "a", "outcome": "worse", "summary": "no gain", "figures": []},
            ]
            with open(os.path.join(root, "analysis", "demo", "plans", "tree.jsonl"), "w", encoding="utf-8") as fh:
                fh.write("\n".join(json.dumps(e) for e in events) + "\n")

            # Frozen branch commit denied via single gate_run.py --all --host opencode tool call
            payload = {"tool_name": "shell", "tool_input": {"command": "git commit -m x"},
                       "cwd": root, "session_id": "oc-1", "tool_use_id": "c1"}
            proc = subprocess.run(
                [sys.executable, os.path.join(HOOKS, "gate_run.py"), "--all", "--host", "opencode", "tool"],
                input=json.dumps(payload).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(os.environ, LL_ALL_HOOKS="1"),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            reply = json.loads(proc.stdout.decode("utf-8"))
            self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn("frozen", reply["hookSpecificOutput"]["permissionDecisionReason"])

            # Stop blocks once with stop_hook_active=False, then allows on steer retry with stop_hook_active=True
            stop1 = subprocess.run(
                [sys.executable, os.path.join(HOOKS, "gate_run.py"), "--all", "--host", "opencode", "stop"],
                input=json.dumps({"cwd": root, "session_id": "oc-1", "last_assistant_message": "done",
                                  "stop_hook_active": False}).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(os.environ, LL_ALL_HOOKS="1"),
            )
            self.assertEqual(stop1.returncode, 0, stop1.stderr)
            r1 = json.loads(stop1.stdout.decode("utf-8"))
            self.assertEqual(r1.get("decision"), "block")

            stop2 = subprocess.run(
                [sys.executable, os.path.join(HOOKS, "gate_run.py"), "--all", "--host", "opencode", "stop"],
                input=json.dumps({"cwd": root, "session_id": "oc-1", "last_assistant_message": "done",
                                  "stop_hook_active": True}).encode("utf-8"),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=dict(os.environ, LL_ALL_HOOKS="1"),
            )
            self.assertEqual(stop2.returncode, 0, stop2.stderr)
            r2 = json.loads(stop2.stdout.decode("utf-8")) if stop2.stdout.strip() else {}
            self.assertNotEqual(r2.get("decision"), "block")


if __name__ == "__main__":
    unittest.main()
