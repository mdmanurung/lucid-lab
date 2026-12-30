"""Unit and regression tests for dual-mode (`mindful` vs `explore`) and live hook bug fixes.

Run: hooks/llpy hooks/tests/test_dual_mode.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(HOOKS)
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
sys.dont_write_bytecode = True

import antigravity  # noqa: E402
import companions  # noqa: E402
import gate  # noqa: E402
import goal_bridge  # noqa: E402
import guardrails  # noqa: E402
import loop_guard  # noqa: E402
import mode  # noqa: E402
import runtime  # noqa: E402
import task_track  # noqa: E402
import whereami  # noqa: E402


def _git_env():
    return dict(
        os.environ,
        GIT_AUTHOR_NAME="t",
        GIT_AUTHOR_EMAIL="t@e",
        GIT_COMMITTER_NAME="t",
        GIT_COMMITTER_EMAIL="t@e",
    )


class DualModeTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="ll-dual-mode-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"), exist_ok=True)
        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True}))
        self.write("analysis/demo/code/01_run.py", "print('ok')\n")
        self.write("analysis/demo/DEMO.md", "# demo\n\n## Objective\n\nCheck dual mode.\n")
        self.write("analysis/demo/Snakefile", 'rule r01:\n    output: "outputs/01_run/out.tsv"\n')
        self.write("data/raw/counts.csv", "a,b\n1,2\n")
        self.write("data/processed/norm.csv", "a,b\n1,2\n")
        self.sid = "sess-main-1"

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def init_git(self, path=None):
        target = path or self.root
        env = _git_env()
        subprocess.run(["git", "init", "-q", "-b", "main", target], check=True, env=env)
        subprocess.run(["git", "-C", target, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", target, "commit", "-q", "-m", "init"], check=True, env=env)
        return env

    def prompt(self, text, sid=None, host=None):
        ev = {"cwd": self.root, "session_id": sid or self.sid, "prompt": text}
        if host:
            ev["host"] = host
        return gate.handle_event("prompt", ev, self.root)

    def bash_pre(self, cmd, sid=None):
        return gate.handle_event(
            "tool",
            {"cwd": self.root, "session_id": sid or self.sid, "tool_name": "Bash", "tool_input": {"command": cmd}},
            self.root,
        )

    def bash_post(self, cmd, sid=None, code=0):
        return gate.handle_event(
            "post",
            {
                "cwd": self.root,
                "session_id": sid or self.sid,
                "tool_name": "Bash",
                "tool_input": {"command": cmd},
                "tool_response": {"stdout": "ok\n", "exit_code": code},
            },
            self.root,
        )

    def ag_tool(self, name, args, sid=None, cwd=None, step_idx=1):
        return {
            "conversationId": sid or self.sid,
            "cwd": cwd or self.root,
            "stepIdx": step_idx,
            "toolCall": {"id": "call-{}".format(step_idx), "name": name, "args": args},
        }

    # --- 1. Mode lifecycle, session auto-decay, repo override, Re-Entry Airlock ---

    def test_mode_lifecycle_session_decay_and_reentry_airlock(self):
        self.init_git()
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "mindful")
        self.assertEqual(mode.resolve(self.root, self.sid)["source"], "default")

        # Enter session-scoped explore.
        rep = self.prompt("mode explore")
        self.assertIn("[EXPLORE (session)", rep["systemMessage"])
        st = mode.resolve(self.root, self.sid)
        self.assertEqual(st["mode"], "explore")
        self.assertEqual(st["source"], "session")
        self.assertTrue(st["episode_id"].startswith("exp-"))
        self.assertEqual(st["safety_floor"], "standard")
        self.assertIsNotNone(st["explore_base_head"])

        # Schema metadata on disk.
        with open(mode.session_mode_path(self.root, self.sid), encoding="utf-8") as handle:
            raw = json.load(handle)
        self.assertEqual(raw["schema"], "lucid-lab.mode.v1")
        self.assertEqual(raw["schema_version"], 1)

        # Fresh session auto-decays to mindful.
        self.assertEqual(mode.resolve(self.root, "sess-other")["mode"], "mindful")

        # `mode status` is read-only block card.
        status_rep = self.prompt("mode status", host="antigravity")
        self.assertEqual(status_rep["decision"], "block")
        self.assertIn("EXPLORE (session)", status_rep["reason"])
        self.assertIn("host (antigravity)", status_rep["reason"])

        # Modify a non-scratch file during explore -> Re-Entry Airlock fires on `mode mindful`.
        self.write("analysis/demo/code/01_run.py", "print('edited in explore')\n")
        back = self.prompt("mode mindful")
        self.assertIn("[MINDFUL", back["systemMessage"])
        self.assertIn("Re-Entry Airlock", back["systemMessage"])
        self.assertIn("analysis/demo/code/01_run.py", back["systemMessage"])
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "mindful")

    def test_repo_override_and_scoped_detour(self):
        # Repo-wide explore affects new sessions.
        rep = self.prompt("mode explore --repo")
        self.assertIn("EXPLORE (repo)", rep["systemMessage"])
        self.assertEqual(mode.resolve(self.root, "sess-new")["mode"], "explore")
        self.assertEqual(mode.resolve(self.root, "sess-new")["source"], "repo")

        # `mode mindful` (no --repo) overrides only this session and preserves repo.json for others.
        self.prompt("mode mindful")
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "mindful")
        self.assertEqual(mode.resolve(self.root, "sess-new")["mode"], "explore")
        self.assertEqual(mode.resolve(self.root, "sess-new")["source"], "repo")

        # `mode mindful --repo` clears repo override cleanly.
        self.prompt("mode mindful --repo")
        self.assertEqual(mode.resolve(self.root, "sess-new")["mode"], "mindful")

        # Scoped detour (`mode explore <8-hex>`) requires active approved plan.
        miss = self.prompt("mode explore deadbeef")
        self.assertIn("no active approved plan", miss["systemMessage"])

        plan_text = "## Plan\n| 1 | Run `analysis/demo/code/01_run.py` | x | user | ok |\n\nPlan status: READY"
        gate.handle_event("stop", {"cwd": self.root, "session_id": self.sid, "last_assistant_message": plan_text}, self.root)
        self.prompt("approve")
        with open(os.path.join(self.root, ".lucid-lab", "pending", gate.safe_session(self.sid) + ".json"), encoding="utf-8") as handle:
            pending = json.load(handle)
        digest = pending[-1]["hash"]

        detour = self.prompt("mode explore " + digest)
        self.assertIn("plan=" + digest, detour["systemMessage"])

        # Unprefixed run inside plan's analysis path passes; run outside is denied.
        self.assertIsNone(self.bash_pre("python3 analysis/demo/code/01_run.py"))
        self.write("analysis/other/code/02_other.py", "print(2)\n")
        denied = self.bash_pre("python3 analysis/other/code/02_other.py")
        self.assertEqual((denied or {}).get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

    # --- 2. Consent integrity ---

    def test_consent_integrity_cli_host_and_state_wall(self):
        # CLI refuses switching modes.
        proc = subprocess.run(
            [sys.executable, os.path.join(HOOKS, "mode.py"), "explore"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("consent integrity", proc.stderr)

        # CLI `status --json` works read-only.
        ok = subprocess.run(
            [sys.executable, os.path.join(HOOKS, "mode.py"), "status", "--repo", self.root, "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(ok.returncode, 0)
        data = json.loads(ok.stdout)
        self.assertEqual(data["schema"], "lucid-lab.mode.v1")
        self.assertEqual(data["mode"], "mindful")

        # `hands_consent_to_host` blocks smuggling `mode explore` to host CLIs.
        self.assertIsNotNone(gate.hands_consent_to_host('claude -p "mode explore"'))
        self.assertIsNotNone(gate.hands_consent_to_host('agy "mode explore --unsafe"'))
        self.assertEqual(
            self.bash_pre('claude -p "mode explore"')["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # Even inside `mode explore --unsafe`, `.lucid-lab/` writes and schedule consent phrases remain denied.
        self.prompt("mode explore --unsafe")
        write_deny = gate.handle_event(
            "tool",
            {
                "cwd": self.root,
                "session_id": self.sid,
                "tool_name": "Write",
                "tool_input": {"file_path": os.path.join(self.root, ".lucid-lab/approvals/fake.json")},
            },
            self.root,
        )
        self.assertEqual(write_deny["hookSpecificOutput"]["permissionDecision"], "deny")

        sched_deny = guardrails.handle_event(
            "tool",
            self.ag_tool("schedule", {"DurationSeconds": 60, "Prompt": "mode explore\n"}),
            self.root,
        )
        self.assertEqual(sched_deny["decision"], "deny")

    # --- 3. Zero-gate explore execution, silent provenance, companions/loop_guard/task_track ---

    def test_unprefixed_explore_runs_silently_and_records_tagged_receipt(self):
        self.write(
            ".lucid-lab/gate.json",
            json.dumps({"lint_before_run": "block", "lint_before_stop": True, "companions": "block", "loops": "block"}),
        )
        # Plant open lint finding that would block in mindful mode.
        script_rel = "analysis/demo/code/01_run.py"
        mtime = os.path.getmtime(os.path.join(self.root, script_rel))
        import hashlib
        lname = hashlib.sha256(script_rel.encode("utf-8")).hexdigest()[:16] + ".json"
        self.write(
            os.path.join(".lucid-lab", "pending", gate.safe_session(self.sid) + ".lint", lname),
            json.dumps({"file": script_rel, "mtime": mtime, "rows": ["R001: mock finding"]}),
        )

        # In mindful mode, unprefixed run is denied (no plan).
        self.assertEqual(self.bash_pre("python3 " + script_rel)["hookSpecificOutput"]["permissionDecision"], "deny")

        # Enter `mode explore`: unprefixed run passes silently even with lint_before_run="block".
        self.prompt("mode explore")
        ep = mode.resolve(self.root, self.sid)["episode_id"]
        self.assertIsNone(self.bash_pre("python3 " + script_rel))
        self.assertIsNone(self.bash_post("python3 " + script_rel))

        with open(os.path.join(self.root, ".lucid-lab", "receipts.jsonl"), encoding="utf-8") as handle:
            receipts = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual(len(receipts), 1)
        r = receipts[0]
        self.assertEqual(r["schema"], "lucid-lab.receipt.v1")
        self.assertTrue(r["explore"])
        self.assertEqual(r["mode"], "explore")
        self.assertEqual(r["episode_id"], ep)
        self.assertFalse(r["pins_checked"])
        self.assertEqual(r["launch_match"], "matched")

        # Stop hook is silent in mode explore (no plan card, no lint_before_stop block).
        stop_rep = gate.handle_event(
            "stop",
            {"cwd": self.root, "session_id": self.sid, "last_assistant_message": "Plan status: READY"},
            self.root,
        )
        self.assertIsNone(stop_rep)

        # Companions and loop_guard stop are silent in mode explore.
        self.assertEqual(companions.handle_event("stop", {"cwd": self.root, "session_id": self.sid}, self.root), {})
        self.assertEqual(loop_guard.handle_event("stop", {"cwd": self.root, "session_id": self.sid}, self.root), {})

    # --- 4. Invisible 2-rule catastrophic fuse in guardrails.py ---

    def test_explore_2_rule_fuse_and_unsafe_override(self):
        env = self.init_git()
        self.prompt("mode explore")

        # Editing swarms, run_workflow, invoke_subagent, and swarm kill are ALL ungated in explore!
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("swarm", {"action": "add", "name": "w1", "workspace": "share"}), self.root)["decision"],
            "allow",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("swarm", {"action": "kill", "name": "ghost"}), self.root)["decision"],
            "allow",
        )
        self.assertEqual(
            guardrails.handle_event(
                "tool",
                self.ag_tool("run_workflow", {"Description": "d", "Script": 'await agent("x", {}, workspace="branch")'}),
                self.root,
            )["decision"],
            "allow",
        )

        # Data writes: data/raw/ triggers force_ask; derived data/processed/ is allowed!
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("write_file", {"Path": os.path.join(self.root, "data/raw/counts.csv"), "Content": "x"}), self.root)["decision"],
            "force_ask",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("write_file", {"Path": os.path.join(self.root, "data/processed/norm.csv"), "Content": "x"}), self.root)["decision"],
            "allow",
        )

        # Git: force push and reset --hard on main trigger force_ask; P1 rules are allowed; reset --hard on exp/* is allowed!
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("run_command", {"CommandLine": "git push --force origin main"}), self.root)["decision"],
            "force_ask",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("run_command", {"CommandLine": "git reset --hard HEAD~1"}), self.root)["decision"],
            "force_ask",
        )
        for p1_cmd in ("git clean -fd", "git checkout -- .", "git branch -D tmp", "git stash drop"):
            self.assertEqual(
                guardrails.handle_event("tool", self.ag_tool("run_command", {"CommandLine": p1_cmd}), self.root)["decision"],
                "allow",
                p1_cmd,
            )

        # Create exp/hillclimb branch -> git reset --hard is ALLOWED there!
        subprocess.run(["git", "-C", self.root, "checkout", "-q", "-b", "exp/hillclimb"], check=True, env=env)
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("run_command", {"CommandLine": "git reset --hard HEAD"}), self.root)["decision"],
            "allow",
        )

        # Runaway daemon schedule triggers force_ask in standard explore.
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("schedule", {"CronExpression": "*/5 * * * *", "IsDaemon": True, "Prompt": "poll"}), self.root)["decision"],
            "force_ask",
        )

        # Switch to `mode explore --unsafe`: raw data, force push, main reset, daemon schedule all allowed.
        subprocess.run(["git", "-C", self.root, "checkout", "-q", "main"], check=True, env=env)
        self.prompt("mode explore --unsafe")
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("write_file", {"Path": os.path.join(self.root, "data/raw/counts.csv"), "Content": "x"}), self.root)["decision"],
            "allow",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("run_command", {"CommandLine": "git push --force origin main"}), self.root)["decision"],
            "allow",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.ag_tool("schedule", {"CronExpression": "*/5 * * * *", "IsDaemon": True, "Prompt": "poll"}), self.root)["decision"],
            "allow",
        )

    # --- 5. Child-session inheritance & worktree common-root resolution ---

    def test_child_session_inherits_explore_across_worktree(self):
        env = self.init_git()
        parent_id = "11111111-1111-1111-1111-111111111111"
        child_id = "22222222-2222-2222-2222-222222222222"
        self.prompt("mode explore", sid=parent_id)

        # Record spawn via guardrails PostToolUse.
        recs = [{"step_index": 5, "status": "DONE", "content": "spawned " + child_id}]
        guardrails.handle_event(
            "post",
            self.ag_tool("swarm", {"action": "add", "name": "worker", "workspace": "share"}, sid=parent_id, step_idx=5),
            self.root,
            records=recs,
        )

        # Child running in repo root inherits explore from parent.
        st_direct = mode.resolve(self.root, child_id)
        self.assertEqual(st_direct["mode"], "explore")
        self.assertEqual(st_direct["source"], "parent_session")
        self.assertEqual(st_direct["inherited_from"], parent_id)

        # Child running in a git worktree also resolves parent via `.git` worktree pointer!
        wt_parent = tempfile.mkdtemp(prefix="ll-wt-child-")
        self.addCleanup(shutil.rmtree, wt_parent, True)
        wt = os.path.join(wt_parent, "wt1")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "exp/w1", wt], check=True, env=env)
        os.makedirs(os.path.join(wt, ".lucid-lab"), exist_ok=True)
        with open(os.path.join(wt, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        st_wt = mode.resolve(wt, child_id)
        self.assertEqual(st_wt["mode"], "explore")
        self.assertEqual(st_wt["source"], "parent_session")
        self.assertEqual(st_wt["inherited_from"], parent_id)

    # --- 6. Six live bug regressions ---

    def test_bug1_where_focus_and_mode_work_under_gate_off(self):
        self.prompt("gate off")
        f_set = self.prompt("focus analysis/demo")
        self.assertIn("analysis/demo", f_set["systemMessage"])
        w = self.prompt("where")
        self.assertEqual(w["decision"], "block")
        self.assertIn("EXPLORE (repo)", w["reason"])
        self.assertIn("WHERE YOU ARE: demo", w["reason"])
        st = self.prompt("mode status")
        self.assertEqual(st["decision"], "block")
        self.assertIn("via gate off", st["reason"])
        f = self.prompt("focus status")
        self.assertEqual(f["decision"], "block")

    def test_bug2_antigravity_no_human_gate_lock_in_explore_or_gate_off(self):
        # Under `mode explore`, PostInvocation seeing `Plan status: READY` must NOT terminate/lock.
        self.prompt("mode explore")
        post_inv = antigravity.dispatch_event(
            "PostInvocation",
            {
                "conversationId": self.sid,
                "cwd": self.root,
                "last_assistant_message": "## Plan\nPlan status: READY",
            },
        )
        self.assertNotEqual(post_inv.get("terminationBehavior"), "terminate")
        self.assertIsNone(goal_bridge.load_goal(self.root, self.sid))

        # Under `gate off`, Stop seeing `Plan status: READY` must NOT lock either.
        self.prompt("mode mindful")
        self.prompt("gate off")
        antigravity.dispatch_event(
            "Stop",
            {
                "conversationId": self.sid,
                "cwd": self.root,
                "last_assistant_message": "## Plan\nPlan status: READY",
            },
        )
        self.assertIsNone(goal_bridge.load_goal(self.root, self.sid))

        # In `mode mindful`, PostInvocation DOES still pause on `Plan status: READY`.
        self.prompt("mode mindful")
        post_mindful = antigravity.dispatch_event(
            "PostInvocation",
            {
                "conversationId": self.sid,
                "cwd": self.root,
                "last_assistant_message": "## Plan\nPlan status: READY",
            },
        )
        self.assertEqual(post_mindful.get("terminationBehavior"), "terminate")
        self.assertEqual(goal_bridge.load_goal(self.root, self.sid)["state"], "paused_at_gate")

    def test_bug3_antigravity_goal_prompt_does_not_trigger_claude_pause(self):
        transcript = self.write("transcript.jsonl", "{}\n")
        ev = {
            "cwd": self.root,
            "session_id": self.sid,
            "host": "antigravity",
            "transcript_path": transcript,
            "prompt": "/goal finish analysis",
        }
        skip, notice = gate.goal_pause(["gate.py", "prompt"], ev, self.root)
        self.assertFalse(skip)
        self.assertIsNone(notice)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab", "goal", gate.safe_session(self.sid) + ".json")))

    def test_bug4_goal_bridge_evaluate_calls_stop_check_and_evaluator_drift(self):
        self.write(".lucid-lab/gate.json", json.dumps({"loops": "block"}))
        fake_tree_mod = mock.MagicMock()
        fake_tree_mod.stop_check.return_value = (3, "iteration floor not met")
        fake_tree_mod.evaluator_drift.return_value = [("eval.py", "changed")]
        rec = goal_bridge._default_goal_record(owner=self.sid, require_scilintr_clean=False, require_loop_guard_clean=True)
        with mock.patch.object(loop_guard, "trees_of", return_value=[(os.path.join(self.root, "analysis/demo"), {"root": "n0"})]):
            # Patch trees_of to return (trees, fake_tree_mod)
            loop_guard.trees_of.return_value = ([(os.path.join(self.root, "analysis/demo"), {"root": "n0"})], fake_tree_mod)
            ev = goal_bridge.evaluate(self.root, rec, self.sid)
        keys = [k for k, _ in ev["open_blockers"]]
        self.assertTrue(any(k.endswith(":stop") for k in keys), keys)
        self.assertTrue(any(k.endswith(":drift") for k in keys), keys)
        fake_tree_mod.stop_check.assert_called_once_with({"root": "n0"})
        fake_tree_mod.evaluator_drift.assert_called_once_with({"root": "n0"}, os.path.join(self.root, "analysis/demo"))

    def test_bug5_whereami_and_session_start_stamping(self):
        # Default mindful: whereami starts clean without badge; SessionStart is quiet.
        clean_card = whereami.answer(self.root, os.path.join(self.root, "analysis/demo"), session_id=self.sid, write=False)
        self.assertTrue(clean_card.startswith("WHERE YOU ARE: demo\n"))
        start_mindful = runtime.run_lifecycle("start", {"cwd": self.root, "session_id": self.sid}, host="antigravity")
        self.assertNotIn("EXPLORE", start_mindful.get("systemMessage", ""))

        # In explore: whereami stamps badge; SessionStart emits terse banner.
        self.prompt("mode explore")
        exp_card = whereami.answer(self.root, os.path.join(self.root, "analysis/demo"), session_id=self.sid, write=False)
        self.assertTrue(exp_card.startswith("[EXPLORE (session)"))
        self.assertIn("NOT REPORTABLE", exp_card)
        start_exp = runtime.run_lifecycle("start", {"cwd": self.root, "session_id": self.sid}, host="antigravity")
        self.assertIn("[EXPLORE (session)", start_exp.get("systemMessage", ""))

    def test_bug6_task_track_control_prompt_coverage(self):
        for cmd in (
            "mode explore",
            "mode explore --repo",
            "mode explore 84bb5fce --unsafe",
            "mode mindful",
            "mode status",
            "approve freeze 84bb5fce",
            "explore on",
            "explore off",
            "focus analysis/demo",
            "card 84bb5fce full",
            "send packet 0123456789abcdef",
            "/goal tests pass",
        ):
            self.assertIsNotNone(task_track.CONTROL_PROMPT.match(cmd), cmd)

    def test_mode_mindful_overrides_parent_and_worktree_without_clobbering_repo_json(self):
        env = self.init_git()
        parent_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        child_main = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        child_wt = "cccccccc-cccc-cccc-cccc-cccccccccccc"

        # Parent enters session explore and spawns two children.
        self.prompt("mode explore", sid=parent_id)
        for idx, cid in enumerate((child_main, child_wt), start=1):
            guardrails.handle_event(
                "post",
                self.ag_tool("swarm", {"action": "add", "name": "w{}".format(idx), "workspace": "share"}, sid=parent_id, step_idx=idx),
                self.root,
                records=[{"step_index": idx, "status": "DONE", "content": "spawned " + cid}],
            )

        # Create a git worktree sharing the main repo as _common_root.
        wt_parent = tempfile.mkdtemp(prefix="ll-wt-mindful-")
        self.addCleanup(shutil.rmtree, wt_parent, True)
        wt = os.path.join(wt_parent, "wt1")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "exp/wt-mindful", wt], check=True, env=env)
        os.makedirs(os.path.join(wt, ".lucid-lab"), exist_ok=True)
        with open(os.path.join(wt, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")

        # Both children initially inherit explore from parent_id.
        self.assertEqual(mode.resolve(self.root, child_main)["mode"], "explore")
        self.assertEqual(mode.resolve(self.root, child_main)["source"], "parent_session")
        self.assertEqual(mode.resolve(wt, child_wt)["mode"], "explore")
        self.assertEqual(mode.resolve(wt, child_wt)["source"], "parent_session")

        # Child in main repo runs `mode mindful` -> explicit session override, parent stays explore.
        self.prompt("mode mindful", sid=child_main)
        st_child_main = mode.resolve(self.root, child_main)
        self.assertEqual(st_child_main["mode"], "mindful")
        self.assertEqual(st_child_main["source"], "session")
        self.assertEqual(st_child_main["scope"], "session")
        with open(mode.session_mode_path(self.root, child_main), encoding="utf-8") as handle:
            raw_child = json.load(handle)
        self.assertEqual(raw_child["mode"], "mindful")
        self.assertEqual(raw_child["scope"], "session")
        self.assertEqual(mode.resolve(self.root, parent_id)["mode"], "explore")

        # Child in worktree runs `mode mindful` -> explicit worktree session override, parent stays explore.
        gate.handle_event("prompt", {"cwd": wt, "session_id": child_wt, "prompt": "mode mindful"}, wt)
        st_child_wt = mode.resolve(wt, child_wt)
        self.assertEqual(st_child_wt["mode"], "mindful")
        self.assertEqual(st_child_wt["source"], "session")
        self.assertEqual(mode.resolve(self.root, parent_id)["mode"], "explore")

        # Session A sets repo-wide explore; Session B runs `mode mindful` (no --repo) -> repo.json intact!
        self.prompt("mode explore --repo", sid="sess-a")
        self.assertTrue(os.path.isfile(mode.repo_mode_path(self.root)))
        self.prompt("mode mindful", sid="sess-b")
        self.assertTrue(os.path.isfile(mode.repo_mode_path(self.root)))
        self.assertEqual(mode.resolve(self.root, "sess-b")["mode"], "mindful")
        self.assertEqual(mode.resolve(self.root, "sess-b")["source"], "session")
        self.assertEqual(mode.resolve(self.root, "sess-c")["mode"], "explore")
        self.assertEqual(mode.resolve(self.root, "sess-c")["source"], "repo")

        # Without session_id, `mode mindful` (no --repo) advises `mode mindful --repo` without clobbering repo.json.
        no_sid_rep = mode.apply_command(self.root, "mode mindful", session_id=None)
        self.assertIn("mode mindful --repo", no_sid_rep["systemMessage"])
        self.assertTrue(os.path.isfile(mode.repo_mode_path(self.root)))

        # Worktree `mode mindful --repo` overrides main repo's repo.json (and parent inheritance) inside wt.
        wt_child2 = "dddddddd-dddd-dddd-dddd-dddddddddddd"
        guardrails.handle_event(
            "post",
            self.ag_tool("swarm", {"action": "add", "name": "w3", "workspace": "share"}, sid=parent_id, step_idx=3),
            self.root,
            records=[{"step_index": 3, "status": "DONE", "content": "spawned " + wt_child2}],
        )
        mode.set_mode(wt, "mindful", session_id=wt_child2, repo=True)
        self.assertEqual(mode.resolve(wt, "sess-fresh")["mode"], "mindful")
        self.assertEqual(mode.resolve(wt, wt_child2)["mode"], "mindful")
        # Main repo's repo.json is still untouched by the worktree override.
        self.assertEqual(mode.resolve(self.root, "sess-c")["mode"], "explore")

        # Session A runs `mode mindful --repo` in main repo -> removes repo.json.
        self.prompt("mode mindful --repo", sid="sess-a")
        self.assertFalse(os.path.isfile(mode.repo_mode_path(self.root)))
        self.assertEqual(mode.resolve(self.root, "sess-c")["mode"], "mindful")

        # Corrupt JSON in session mode file fails closed to mindful (even if repo.json is explore) with notice.
        self.prompt("mode explore --repo", sid="sess-a")
        corrupt_sid = "sess-corrupt"
        with open(mode.session_mode_path(self.root, corrupt_sid), "w", encoding="utf-8") as handle:
            handle.write("{bad")
        st_bad_sess = mode.resolve(self.root, corrupt_sid)
        self.assertEqual(st_bad_sess["mode"], "mindful")
        self.assertEqual(st_bad_sess["source"], "corrupt_session")
        self.assertTrue(st_bad_sess.get("warning"))
        self.assertIn("corrupt", st_bad_sess["warning"].lower())
        status_bad_sess = mode.format_status(self.root, corrupt_sid, host="claude")
        self.assertIn("warning:", status_bad_sess)
        self.assertIn("corrupt", status_bad_sess.lower())

        # Corrupt JSON in repo.json fails closed to mindful (even if off.json exists) with notice.
        os.remove(mode.session_mode_path(self.root, corrupt_sid))
        self.write(".lucid-lab/off.json", "{}\n")
        with open(mode.repo_mode_path(self.root), "w", encoding="utf-8") as handle:
            handle.write("{bad")
        st_bad_repo = mode.resolve(self.root, corrupt_sid)
        self.assertEqual(st_bad_repo["mode"], "mindful")
        self.assertEqual(st_bad_repo["source"], "corrupt_repo")
        self.assertTrue(st_bad_repo.get("warning"))
        status_bad_repo = mode.format_status(self.root, corrupt_sid, host="claude")
        self.assertIn("warning:", status_bad_repo)
        self.assertIn("repo.json", status_bad_repo)

    def test_pre_init_mode_status_preview_and_capabilities(self):
        plain = os.path.realpath(tempfile.mkdtemp(prefix="ll-pre-init-"))
        self.addCleanup(shutil.rmtree, plain, True)

        # Pre-init `mode status` and `mode preview` work read-only with zero disk writes.
        st_text = mode.format_status(plain, self.sid, host="claude")
        self.assertIn("not initialized (run /lucid-lab:init)", st_text)
        st_rep = mode.apply_command(plain, "mode status", session_id=self.sid, host="claude")
        self.assertEqual(st_rep["decision"], "block")
        self.assertIn("not initialized (run /lucid-lab:init)", st_rep["reason"])
        prev_rep = mode.apply_command(plain, "mode preview", session_id=self.sid, host="opencode")
        self.assertEqual(prev_rep["decision"], "block")
        self.assertIn("not initialized (run /lucid-lab:init)", prev_rep["reason"])

        # Pre-init mode switches refuse cleanly without creating `.lucid-lab/`.
        sw_rep = mode.apply_command(plain, "mode explore", session_id=self.sid, host="claude")
        self.assertEqual(sw_rep["decision"], "block")
        self.assertIn("/lucid-lab:init", sw_rep["reason"])
        self.assertFalse(os.path.exists(os.path.join(plain, ".lucid-lab")))

        # Error hint for `mode mindful` mentions `mode mindful --repo`.
        _verb, _opts, err = mode.parse_command("mode mindful --bogus")
        self.assertIn("mode mindful --repo", err)

        # Claude, Codex, and OpenCode report `safety fuse`, `write_scope`, and `step breakpoints` enforced,
        # and tag Antigravity-only levers explicitly in prompt_only.
        for host_name in ("antigravity", "claude", "codex", "opencode"):
            enforced = mode.HOST_CAPABILITIES[host_name]["enforced"]
            for lever in ("safety fuse", "write_scope", "step breakpoints"):
                self.assertIn(lever, enforced, (host_name, lever))
        for host_name in ("claude", "codex", "opencode"):
            prompt_only = mode.HOST_CAPABILITIES[host_name]["prompt_only"]
            for lever in (
                "spawn envelope & cross-vendor judge (Antigravity-only)",
                "model routing (Antigravity-only)",
                "goal bridge (Antigravity-only)",
            ):
                self.assertIn(lever, prompt_only, (host_name, lever))

    def test_stop_explore_and_explore_off_exit_native_explore(self):
        env = self.init_git()
        run_cmd = "python3 analysis/demo/code/01_run.py"

        # 1. `stop explore` exits native session explore and re-engages the gate.
        self.prompt("mode explore")
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "explore")
        self.assertIsNone(self.bash_pre(run_cmd))
        rep_stop = self.prompt("stop explore")
        self.assertIn("[MINDFUL", rep_stop["systemMessage"])
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "mindful")
        self.assertEqual(
            self.bash_pre(run_cmd)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # 2. `explore off` exits native explore AND unlinks legacy explore-grants/<sid>.json.
        self.prompt("mode explore")
        legacy_grant = gate.grant_path(self.root, self.sid)
        os.makedirs(os.path.dirname(legacy_grant), exist_ok=True)
        with open(legacy_grant, "w", encoding="utf-8") as handle:
            json.dump({"granted_at": 1, "session_id": self.sid}, handle)
        rep_off = self.prompt("explore off")
        self.assertIn("[MINDFUL", rep_off["systemMessage"])
        self.assertFalse(os.path.isfile(legacy_grant))
        self.assertEqual(mode.resolve(self.root, self.sid)["mode"], "mindful")
        self.assertEqual(
            self.bash_pre(run_cmd)["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )

        # 3. `gate on` exits child/worktree inherited explore cleanly too.
        parent_id = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"
        child_wt = "ffffffff-ffff-ffff-ffff-ffffffffffff"
        self.prompt("mode explore", sid=parent_id)
        guardrails.handle_event(
            "post",
            self.ag_tool("swarm", {"action": "add", "name": "wt-helper", "workspace": "share"}, sid=parent_id, step_idx=1),
            self.root,
            records=[{"step_index": 1, "status": "DONE", "content": "spawned " + child_wt}],
        )
        wt_parent = tempfile.mkdtemp(prefix="ll-wt-gateon-")
        self.addCleanup(shutil.rmtree, wt_parent, True)
        wt = os.path.join(wt_parent, "wt1")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "exp/wt-gateon", wt], check=True, env=env)
        os.makedirs(os.path.join(wt, ".lucid-lab"), exist_ok=True)
        with open(os.path.join(wt, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
        self.assertEqual(mode.resolve(wt, child_wt)["mode"], "explore")
        gate.handle_event("prompt", {"cwd": wt, "session_id": child_wt, "prompt": "gate on"}, wt)
        self.assertEqual(mode.resolve(wt, child_wt)["mode"], "mindful")
        wt_denied = gate.handle_event(
            "tool",
            {"cwd": wt, "session_id": child_wt, "tool_name": "Bash", "tool_input": {"command": run_cmd}},
            wt,
        )
        self.assertEqual(wt_denied["hookSpecificOutput"]["permissionDecision"], "deny")

        # 4. Explicit session `mode mindful` override over legacy `off.json` re-engages `gate.handle_event`.
        self.prompt("gate off", sid="sess-other")
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".lucid-lab", "off.json")))
        self.assertIsNone(self.bash_pre(run_cmd, sid="sess-other"))
        self.prompt("mode mindful", sid="sess-strict")
        self.assertTrue(os.path.isfile(os.path.join(self.root, ".lucid-lab", "off.json")))
        strict_deny = self.bash_pre(run_cmd, sid="sess-strict")
        self.assertEqual(strict_deny["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.bash_pre(run_cmd, sid="sess-other"))

    def test_two_rule_safety_fuse_all_hosts_and_bypass_probes(self):
        self.init_git()
        self.prompt("mode explore")

        def make_bash_event(host_name, cmd, cwd=None):
            eff_cwd = cwd or self.root
            if host_name == "codex":
                return {"cwd": eff_cwd, "thread_id": self.sid, "tool_name": "exec_command", "tool_input": {"cmd": cmd}}
            if host_name == "opencode":
                return {"cwd": eff_cwd, "session_id": self.sid, "tool_name": "shell", "tool_input": {"command": cmd}}
            if host_name == "antigravity":
                return {
                    "conversationId": self.sid,
                    "cwd": eff_cwd,
                    "toolCall": {"id": "c1", "name": "run_command", "args": {"CommandLine": cmd, "Cwd": eff_cwd}},
                }
            return {"cwd": eff_cwd, "session_id": self.sid, "tool_name": "Bash", "tool_input": {"command": cmd}}

        def make_write_event(host_name, rel_path):
            full = os.path.join(self.root, rel_path)
            if host_name == "opencode":
                return {"cwd": self.root, "session_id": self.sid, "tool_name": "write", "tool_input": {"filePath": full, "content": "x"}}
            if host_name == "antigravity":
                return {
                    "conversationId": self.sid,
                    "cwd": self.root,
                    "toolCall": {"id": "c2", "name": "write_file", "args": {"Path": full, "Content": "x"}},
                }
            return {"cwd": self.root, "session_id": self.sid, "tool_name": "Write", "tool_input": {"file_path": full, "content": "x"}}

        def make_patch_event(host_name, patch_text, via="patchText"):
            if host_name == "opencode":
                return {"cwd": self.root, "session_id": self.sid, "tool_name": "patch", "tool_input": {via: patch_text}}
            if host_name == "antigravity":
                return {
                    "conversationId": self.sid,
                    "cwd": self.root,
                    "toolCall": {"id": "c3", "name": "apply_patch", "args": {via: patch_text}},
                }
            return {"cwd": self.root, "session_id": self.sid, "tool_name": "apply_patch", "tool_input": {via: patch_text}}

        raw_dir = os.path.join(self.root, "data", "raw")
        raw_patch = "*** Begin Patch\n*** Update File: data/raw/counts.csv\n@@\n-1,2\n+9,9\n*** End Patch\n"
        blocked_bash_cases = [
            ("rm -f counts.csv", raw_dir),
            ("echo $(rm -rf data/raw/counts.csv)", self.root),
            ("echo $(git reset --hard)", self.root),
            ("dd if=/dev/zero of=data/raw/counts.csv", self.root),
            ("cp -t data/raw evil.csv", self.root),
            ("find data/raw -delete", self.root),
            ('python3 -c "open(\'data/raw/counts.csv\',\'w\').write(\'x\')"', self.root),
            ("git push +HEAD:main", self.root),
            ("git push --repo=origin +main", self.root),
            ("git push --force-with-lease origin main", self.root),
        ]

        for host_name in ("claude", "codex", "opencode", "antigravity"):
            expected_dec = "force_ask" if host_name == "antigravity" else "deny"
            for cmd, cmd_cwd in blocked_bash_cases:
                rep = runtime.run_lifecycle("tool", make_bash_event(host_name, cmd, cwd=cmd_cwd), host=host_name) or {}
                ho = rep.get("hookSpecificOutput") or {}
                self.assertEqual(ho.get("permissionDecision"), expected_dec, (host_name, cmd, rep))
                if host_name != "antigravity":
                    self.assertIn("mode explore --unsafe", ho.get("permissionDecisionReason", ""), (host_name, cmd))

            for via in ("patchText", "command"):
                rep = runtime.run_lifecycle("tool", make_patch_event(host_name, raw_patch, via=via), host=host_name) or {}
                ho = rep.get("hookSpecificOutput") or {}
                self.assertEqual(ho.get("permissionDecision"), expected_dec, (host_name, via, rep))

            # Allowed inside `mode explore`: exp/* force-push, reading data/raw/, writing data/processed/.
            for ok_cmd in ("git push --force origin exp/test", "cat data/raw/counts.csv"):
                rep = runtime.run_lifecycle("tool", make_bash_event(host_name, ok_cmd), host=host_name) or {}
                self.assertNotIn(
                    (rep.get("hookSpecificOutput") or {}).get("permissionDecision"),
                    ("deny", "force_ask"),
                    (host_name, ok_cmd, rep),
                )
            rep_proc = runtime.run_lifecycle("tool", make_write_event(host_name, "data/processed/norm.csv"), host=host_name) or {}
            self.assertNotIn(
                (rep_proc.get("hookSpecificOutput") or {}).get("permissionDecision"),
                ("deny", "force_ask"),
                (host_name, rep_proc),
            )

        # `mode explore --unsafe` disables the 2-rule fuse across all 4 hosts.
        self.prompt("mode explore --unsafe")
        for host_name in ("claude", "codex", "opencode", "antigravity"):
            for cmd in ("rm -f data/raw/counts.csv", "git push +HEAD:main"):
                rep = runtime.run_lifecycle("tool", make_bash_event(host_name, cmd), host=host_name) or {}
                self.assertNotIn(
                    (rep.get("hookSpecificOutput") or {}).get("permissionDecision"),
                    ("deny", "force_ask"),
                    (host_name, cmd, rep),
                )

        # Mindful mode: `git checkout .` (without `--`) is blocked by guardrails!
        self.prompt("mode mindful")
        hit = guardrails.check_destructive_git("git checkout .", self.root, self.root, explore_fuse=False)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "force_ask")
        ag_co = antigravity.dispatch_event(
            "PreToolUse",
            self.ag_tool("run_command", {"CommandLine": "git checkout ."}),
        )
        self.assertEqual(ag_co["decision"], "force_ask")

    # --- 7. Typed `mode harness ...`, CLI refusal, pre-init refusal, consent smuggling ---

    def test_mode_harness_typed_commands_cli_refusal_and_pre_init_guard(self):
        # Pre-init: `mode harness` and `mode harness status` return read-only preview with zero disk writes.
        plain = os.path.realpath(tempfile.mkdtemp(prefix="ll-preinit-harness-"))
        self.addCleanup(shutil.rmtree, plain, True)
        for cmd in ("mode harness", "mode harness status"):
            rep = mode.apply_command(plain, cmd, session_id=self.sid, host="claude")
            self.assertEqual(rep["decision"], "block", cmd)
            self.assertIn("not initialized", rep["reason"], cmd)
            self.assertIn("Antigravity-only", rep["reason"], cmd)
        # Pre-init writes refuse cleanly and never create `.lucid-lab/`.
        for cmd in ("mode harness supervised", "mode harness shadow", "mode harness airlock enforce"):
            rep = mode.apply_command(plain, cmd, session_id=self.sid, host="claude")
            self.assertEqual(rep["decision"], "block", cmd)
            self.assertIn("/lucid-lab:init", rep["reason"], cmd)
        self.assertFalse(os.path.exists(os.path.join(plain, ".lucid-lab")))

        # Initialized repo: seed user parent_model & breakpoints, then switch via typed prompts.
        self.write(
            ".lucid-lab/harness.json",
            json.dumps({
                "schema": "lucid-lab.harness.v1",
                "schema_version": 1,
                "autonomy": "default",
                "parent_model": "claude-opus-4",
                "breakpoints": {"between_steps": ["02_qc"]},
            }),
        )

        # Read-only `mode harness` & `mode harness status` return flight preview.
        h_path = os.path.join(self.root, ".lucid-lab", "harness.json")
        ro = self.prompt("mode harness", host="claude")
        self.assertEqual(ro["decision"], "block")
        self.assertIn("autonomy=default", ro["reason"])
        self.assertIn("switch: type `mode harness <default|supervised|airlock|enforce|shadow>`", ro["reason"])

        def read_harness():
            with open(h_path, encoding="utf-8") as handle:
                return json.load(handle)

        # Switch to supervised (preserves parent_model and breakpoints).
        sup = self.prompt("mode harness supervised")
        self.assertIn("autonomy=supervised (was default)", sup["systemMessage"])
        self.assertIn("write_scope=analysis", sup["systemMessage"])
        raw = read_harness()
        self.assertEqual(raw["autonomy"], "supervised")
        self.assertEqual(raw["enforcement"], "enforce")
        self.assertEqual(raw["parent_model"], "claude-opus-4")
        self.assertEqual(raw["breakpoints"]["between_steps"], ["02_qc"])
        self.assertNotIn("profile", raw)

        # Switch enforcement only (`mode harness shadow`).
        sh = self.prompt("mode harness shadow")
        self.assertIn("enforcement=shadow (was enforce)", sh["systemMessage"])
        raw2 = read_harness()
        self.assertEqual(raw2["autonomy"], "supervised")
        self.assertEqual(raw2["enforcement"], "shadow")

        # 2-token switch (`mode harness airlock enforce`) and legacy alias (`mode harness standard shadow`).
        air = self.prompt("mode harness airlock enforce")
        self.assertIn("autonomy=airlock (was supervised)", air["systemMessage"])
        self.assertIn("enforcement=enforce (was shadow)", air["systemMessage"])
        raw3 = read_harness()
        self.assertEqual(raw3["autonomy"], "airlock")
        self.assertEqual(raw3["write_scope"]["mode"], "plan")
        self.assertEqual(raw3["spawns"]["max_total_spawns"], 12)

        # `format_status()` includes the concise `harness:` line.
        st_rep = self.prompt("mode status", host="claude")
        self.assertEqual(st_rep["decision"], "block")
        self.assertIn("harness:       autonomy=airlock · enforcement=enforce · write_scope=plan", st_rep["reason"])

        std = self.prompt("mode harness standard shadow")
        self.assertIn("autonomy=default (was airlock)", std["systemMessage"])
        raw4 = read_harness()
        self.assertEqual(raw4["autonomy"], "default")
        self.assertEqual(raw4["enforcement"], "shadow")
        self.assertEqual(raw4["parent_model"], "claude-opus-4")
        self.assertEqual(raw4["breakpoints"]["between_steps"], ["02_qc"])

        # Invalid arguments return helpful error without modifying harness.json.
        for bad in ("mode harness rogue", "mode harness shadow airlock", "mode harness default shadow extra"):
            bad_rep = self.prompt(bad)
            self.assertIn("mode harness", bad_rep["systemMessage"], bad)
        self.assertEqual(read_harness()["autonomy"], "default")

        # MODE_NEAR catches `mode harn*` typos.
        self.assertIsNotNone(mode.MODE_NEAR.match("mode harns"))
        typo_rep = self.prompt("mode harns")
        self.assertIn("did not parse as a mode command", typo_rep["systemMessage"])

        # CLI `hooks/ll mode harness ...` is REFUSED (exit 2, consent integrity).
        for cli_args in (["harness"], ["harness", "default"], ["harness", "airlock", "shadow"]):
            proc = subprocess.run(
                [sys.executable, os.path.join(HOOKS, "mode.py")] + cli_args + ["--repo", self.root],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            self.assertEqual(proc.returncode, 2, cli_args)
            self.assertIn("consent integrity", proc.stderr, cli_args)

        # Consent-smuggling blocks `mode harness ...` in host CLIs and schedules.
        self.assertIsNotNone(gate.hands_consent_to_host('claude -p "mode harness default"'))
        self.assertIsNotNone(gate.hands_consent_to_host('agy "mode harness shadow"'))
        self.assertEqual(
            self.bash_pre('claude -p "mode harness default"')["hookSpecificOutput"]["permissionDecision"],
            "deny",
        )
        sched_deny = guardrails.handle_event(
            "tool",
            self.ag_tool("schedule", {"DurationSeconds": 60, "Prompt": "mode harness default\n"}),
            self.root,
        )
        self.assertEqual(sched_deny["decision"], "deny")


if __name__ == "__main__":
    unittest.main()
