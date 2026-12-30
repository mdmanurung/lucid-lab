"""Run: python3 hooks/tests/test_opencode_gate.py

The OpenCode launcher entry point: payload normalization, the approval flow, receipts
(including the missing-exit-status gap), and state protection for edits, writes and patches.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PLUGIN, "hooks"))
import gate
import gate_run
import runtime


class OpenCodeGateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w") as f:
            json.dump({}, f)

    def hook(self, action, **payload):
        payload.setdefault("cwd", self.root)
        payload.setdefault("session_id", "opencode-test")
        result = subprocess.run(
            [sys.executable, os.path.join(PLUGIN, "hooks", "gate_run.py"),
             "--host", "opencode", action], input=json.dumps(payload).encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def receipt(self):
        with open(os.path.join(self.root, ".lucid-lab", "receipts.jsonl")) as f:
            return json.loads(f.read().strip().split("\n")[-1])

    def test_approval_and_receipts(self):
        bash = dict(tool_name="shell", tool_input={"command": "python analysis/x.py"},
                    tool_use_id="call-1")
        blocked = self.hook("tool", **bash)
        self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny")
        plan = "## Plan\n| 1 | run `analysis/x.py` | repo | check |\n\nPlan status: READY"
        notice = self.hook("stop", last_assistant_message=plan)
        digest = notice["systemMessage"].split("approve plan ")[1][:8]
        approved = self.hook("prompt", prompt="approve plan " + digest)
        self.assertIn("approved", approved["systemMessage"])
        self.assertIsNone(self.hook("tool", **bash))
        for payload in ({"status": "completed", "tool_response": {"content": "ok"}},
                        {"status": "completed", "tool_response": {"content": "ok", "exitCode": 7}},
                        # the real OpenCode shell shape: completed even for a nonzero exit,
                        # with the code under metadata.exit and output.exit
                        {"status": "completed", "tool_response": {"metadata": {"status": "completed", "exit": 3},
                                                                  "output": {"exit": 3}}},
                        {"status": "error", "error": {"message": "Command failed", "metadata": {}}}):
            self.hook("post", hook_event_name="PostToolUse", **dict(bash, **payload))
        with open(os.path.join(self.root, ".lucid-lab", "receipts.jsonl")) as f:
            receipts = [json.loads(line) for line in f]
        self.assertEqual([r["exit_status"] for r in receipts], ["unknown", 7, 3, "unknown"])
        self.assertEqual([r["exit_source"] for r in receipts], [None, "response", "response", None])
        self.assertTrue(all(r["host"] == "opencode" for r in receipts))

    def test_the_post_action_derives_the_event_and_maps_the_exit_code(self):
        # What the plugin actually sends: no hook_event_name, an OpenCode tool name, and the
        # shell result. The action supplies PostToolUse, so the exit code must still be read.
        self.hook("post", tool_name="shell", tool_input={"command": "python analysis/x.py"},
                  tool_use_id="c9", status="completed",
                  tool_response={"metadata": {"status": "completed", "exit": 3}, "output": {"exit": 3}})
        receipt = self.receipt()
        self.assertEqual((receipt["exit_status"], receipt["exit_source"]), (3, "response"))
        self.assertEqual(receipt["host"], "opencode")
        self.hook("post", tool_name="shell", tool_input={"command": "python analysis/x.py"},
                  tool_use_id="c10", status="error",
                  error={"message": "Command failed", "metadata": {"exit": 9}})
        receipt = self.receipt()
        self.assertEqual((receipt["exit_status"], receipt["exit_source"]), (9, "response"))

    def test_opencode_shell_exit_code_is_mapped(self):
        for response, expected in (({"metadata": {"exit": 3}, "output": {"exit": 3}}, 3),
                                   ({"metadata": {"exit": 0}}, 0),
                                   ({"output": {"exit": 4}}, 4),
                                   ({"metadata": {"exit": True}}, None),   # a bool is not a code
                                   ({"metadata": {"exit": "3"}}, None),
                                   ({"metadata": {"truncated": False}}, None),
                                   ({}, None),
                                   ("raw", None)):
            event = runtime.normalize_event({"host": "opencode", "hook_event_name": "PostToolUse",
                                             "tool_name": "shell", "tool_input": {"command": "false"},
                                             "tool_response": response}, host="opencode")
            status, source = gate.exit_status(event)[0:2]
            pair = (expected, "response") if expected is not None else ("unknown", None)
            self.assertEqual((status, source), pair, response)

    def test_opencode_missing_status_is_not_success(self):
        # The launcher records no exit code for a completed OpenCode shell result (unless the
        # response carries one), so a receipt must never claim 0 from the event alone.
        self.assertEqual(gate.exit_status({"host": "opencode", "hook_event_name": "PostToolUse",
                                           "tool_response": {"content": "ok"}})[0], "unknown")
        self.assertEqual(gate.exit_status({"host": "opencode", "hook_event_name": "PostToolUse",
                                           "tool_input": {"run_in_background": True},
                                           "tool_response": {}})[0], "unknown")
        self.assertEqual(gate.exit_status({"host": "opencode", "hook_event_name": "PostToolUse",
                                           "tool_response": {"exitCode": 0}})[0:2], (0, "response"))
        self.assertEqual(gate.exit_status({"host": "opencode", "hook_event_name": "PostToolUseFailure",
                                           "error": "Command failed"})[0], "unknown")

    def test_payload_normalization(self):
        event = runtime.normalize_event({"tool_name": "shell", "hook_event_name": "PreToolUse",
                                         "tool_input": {"command": "sbatch run.sh", "background": True}},
                                        host="opencode")
        self.assertEqual(event["tool_name"], "Bash")
        self.assertEqual(event["tool_input"]["command"], "sbatch run.sh")
        self.assertTrue(event["tool_input"]["run_in_background"])
        event = runtime.normalize_event({"tool_name": "edit", "hook_event_name": "PreToolUse",
                                         "tool_input": {"path": "analysis/x.py", "oldString": "a",
                                                        "newString": "b"}}, host="opencode")
        self.assertEqual((event["tool_name"], event["tool_input"]["file_path"]), ("Edit", "analysis/x.py"))
        event = runtime.normalize_event({"tool_name": "write", "hook_event_name": "PreToolUse",
                                         "tool_input": {"path": "analysis/y.py", "content": "x"}}, host="opencode")
        self.assertEqual((event["tool_name"], event["tool_input"]["file_path"]), ("Write", "analysis/y.py"))
        event = runtime.normalize_event({"tool_name": "patch", "hook_event_name": "PreToolUse",
                                         "tool_input": {"patchText": "*** Begin Patch\n*** Add File: a\n+x\n*** End Patch"}},
                                        host="opencode")
        self.assertEqual(event["tool_name"], "apply_patch")
        self.assertIn("*** Add File: a", event["tool_input"]["command"])
        event = runtime.normalize_event({"tool_name": "shell", "hook_event_name": "PostToolUse",
                                         "status": "completed",
                                         "tool_response": {"metadata": {"exit": 3}, "output": {"exit": 3}}},
                                        host="opencode")
        self.assertEqual(event["tool_response"]["exit_code"], 3)
        event = runtime.normalize_event({"tool_name": "read", "hook_event_name": "PreToolUse",
                                         "tool_input": {"path": "README.md"}}, host="opencode")
        self.assertEqual(event["tool_name"], "read")
        event = runtime.normalize_event({"tool_name": "shell", "hook_event_name": "PostToolUse",
                                         "status": "error", "tool_input": {"command": "python x.py"},
                                         "error": {"message": "Command failed", "metadata": {"exitCode": 2}}},
                                        host="opencode")
        self.assertEqual(event["hook_event_name"], "PostToolUseFailure")
        self.assertEqual(event["error"], "Command failed")
        self.assertEqual(event["tool_response"], {"exitCode": 2})
        self.assertNotIn("status", event)

    def test_edit_and_write_protect_state(self):
        for tool, data in (("edit", {"path": ".lucid-lab/gate.json", "oldString": "{}",
                                     "newString": '{"approval_hours": 999}'}),
                           ("write", {"path": ".lucid-lab/approvals/fake.json", "content": "{}"})):
            result = self.hook("tool", tool_name=tool, tool_input=dict(data))
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny", tool)
        self.assertIsNone(self.hook("tool", tool_name="edit", tool_input={
            "path": "README.md", "oldString": "a", "newString": "b"}))

    def test_patch_protects_state_and_move_destination(self):
        for header in ("Add File: .lucid-lab/approvals/fake.json",
                       "Delete File: .lucid-lab/gate.json",
                       "Update File: notes.md\n*** Move to: .lucid-lab/gate.json"):
            result = self.hook("tool", tool_name="patch", tool_input={
                "patchText": "*** Begin Patch\n*** " + header + "\n+x\n*** End Patch"})
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny", header)
        self.assertIsNone(self.hook("tool", tool_name="patch", tool_input={
            "patchText": "*** Begin Patch\n*** Add File: notes.md\n+hello\n*** End Patch"}))

    def test_shell_launcher_blocks_state_writes(self):
        result = self.hook("tool", tool_name="shell", tool_input={
            "command": "echo x > .lucid-lab/approvals/fake.json"})
        self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")


    # The adapter has no classifier of its own: both hosts run gate_run.py, so one table of 0.30.0 stress-test
    # commands (quotes in `$(...)`, heredoc delimiters, cd behind a keyword, sudo options, wrapped shells) must
    # give the same answer here as in hooks/tests/test_gate.py.
    SHELL = staticmethod(lambda command: dict(tool_name="shell", tool_input={"command": command}))
    STRESS_DENIED = (
        """V="$(tr -d '"' < tools/cfg.json)" && python analysis/x.py .""",
        "cat <<END-OF-FILE\ntext\nEND-OF-FILE\npython analysis/x.py",
        "if true; then cd analysis; python x.py; fi",
        "sudo -u bob python analysis/x.py",
        "nohup bash <<'EOF'\npython analysis/x.py\nEOF",
        "dash -c 'python analysis/x.py'",
        "bash -c -l 'python analysis/x.py'",
        "((python analysis/x.py); echo done)",
        "echo 'python analysis/x.py' | (bash)",
        "sudo -nu bob python analysis/x.py",
        """echo "$(echo $'\\'')"; python analysis/x.py""",
    )
    STRESS_ALLOWED = ("git commit -m 'run `python analysis/x.py` first'", "ls # a; python analysis/x.py")

    def test_the_stress_test_commands_are_decided_as_in_the_gate_tests(self):
        for command in self.STRESS_DENIED:
            result = self.hook("tool", **self.SHELL(command))
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny", command)
        for command in self.STRESS_ALLOWED:
            self.assertIsNone(self.hook("tool", **self.SHELL(command)), command)

    def hook_all(self, action, **payload):
        payload.setdefault("cwd", self.root)
        payload.setdefault("session_id", "opencode-all-test")
        result = subprocess.run(
            [sys.executable, os.path.join(PLUGIN, "hooks", "gate_run.py"),
             "--all", "--host", "opencode", action],
            input=json.dumps(payload).encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def test_all_hooks_dual_mode_write_scope_and_fuse(self):
        env = dict(
            os.environ,
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e",
        )
        for rel, body in (
            ("analysis/demo/code/01_prep.py", "print('ok')\n"),
            ("analysis/other/code/99_other.py", "print('other')\n"),
            ("data/raw/counts.csv", "a,b\n1,2\n"),
        ):
            full = os.path.join(self.root, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as handle:
                handle.write(body)
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "init"], check=True, env=env)

        # 1. `mode explore`: unprefixed shell run passes, 2-rule safety fuse still blocks data/raw + non-exp force-push.
        exp_reply = self.hook_all("prompt", prompt="mode explore")
        self.assertIn("EXPLORE", exp_reply.get("systemMessage", ""))
        self.assertIn("Explore contract:", exp_reply["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(self.hook_all("tool", tool_name="shell", tool_input={"command": "python3 analysis/demo/code/01_prep.py"}))

        for tool_name, tool_input in (
            ("shell", {"command": "rm -f data/raw/counts.csv"}),
            ("shell", {"command": "git push +HEAD:main"}),
            ("patch", {"patchText": "*** Begin Patch\n*** Update File: data/raw/counts.csv\n@@\n-1,2\n+9,9\n*** End Patch\n"}),
        ):
            blocked = self.hook_all("tool", tool_name=tool_name, tool_input=tool_input)
            self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny", (tool_name, tool_input))
        self.assertIsNone(self.hook_all("tool", tool_name="shell", tool_input={"command": "git push --force origin exp/test"}))

        # 2. `mode mindful` re-engages plan gate + harness write_scope + cross-host between_steps breakpoint.
        self.hook_all("prompt", prompt="mode mindful")
        denied_run = self.hook_all("tool", tool_name="shell", tool_input={"command": "python3 analysis/demo/code/01_prep.py"})
        self.assertEqual(denied_run["hookSpecificOutput"]["permissionDecision"], "deny")

        plan = "## Plan\n| 1 | Run `analysis/demo/code/01_prep.py` | log1p | user | ok |\n\nPlan status: READY"
        notice = self.hook_all("stop", last_assistant_message=plan)
        digest = notice["systemMessage"].split("approve plan ")[1][:8]
        self.hook_all("prompt", prompt="approve plan " + digest)
        with open(os.path.join(self.root, ".lucid-lab", "harness.json"), "w", encoding="utf-8") as handle:
            json.dump({"autonomy": "airlock", "enforcement": "enforce", "breakpoints": {"between_steps": ["01_prep"]}}, handle)

        denied_edit = self.hook_all(
            "tool",
            tool_name="edit",
            tool_input={"filePath": os.path.join(self.root, "analysis/other/code/99_other.py")},
        )
        self.assertEqual(denied_edit["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.hook_all(
            "tool",
            tool_name="edit",
            tool_input={"filePath": os.path.join(self.root, "analysis/demo/code/01_prep.py")},
        ))

        # Cross-host PostToolUse step breakpoint pauses next PreToolUse!
        post_bp = self.hook_all(
            "post",
            tool_name="shell",
            tool_input={"command": "python3 analysis/demo/code/01_prep.py"},
            status="completed",
            tool_response={"metadata": {"exit": 0}},
        )
        self.assertIn("STEP_BREAKPOINT" if "STEP_BREAKPOINT" in str(post_bp) else "step breakpoint", str(post_bp).lower())
        paused_deny = self.hook_all("tool", tool_name="shell", tool_input={"command": "python3 analysis/demo/code/01_prep.py"})
        self.assertEqual(paused_deny["hookSpecificOutput"]["permissionDecision"], "deny")


if __name__ == "__main__":
    unittest.main()
