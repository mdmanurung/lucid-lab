"""Run: python3 hooks/tests/test_codex_gate.py"""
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


class CodexGateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w") as f:
            json.dump({}, f)

    def hook(self, action, **payload):
        payload.update(cwd=self.root, session_id="codex-test")
        result = subprocess.run(
            [sys.executable, os.path.join(PLUGIN, "hooks", "gate_run.py"),
             "--host", "codex", action], input=json.dumps(payload).encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def test_approval_and_receipts(self):
        bash = dict(tool_name="Bash", tool_input={"command": "python analysis/x.py"})
        blocked = self.hook("tool", **bash)
        self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny")
        plan = "## Plan\n| 1 | run `analysis/x.py` | repo | check |\n\nPlan status: READY"
        notice = self.hook("stop", last_assistant_message=plan)
        digest = notice["systemMessage"].split("approve plan ")[1][:8]
        self.hook("prompt", prompt="approve plan " + digest)
        self.assertIsNone(self.hook("tool", **bash))
        for response in ({"exit_code": 0}, {"exit_code": 7}, {"output": "no exit status"}):
            self.hook("post", hook_event_name="PostToolUse", tool_response=response, **bash)
        with open(os.path.join(self.root, ".lucid-lab", "receipts.jsonl")) as f:
            receipts = [json.loads(line) for line in f]
        self.assertEqual([r["exit_status"] for r in receipts], [0, 7, "unknown"])
        self.assertTrue(all(r["host"] == "codex" for r in receipts))

    def test_parking_an_idea_leaves_a_waiting_plan_approvable(self):
        plan = "## Plan\n| 1 | run `analysis/x.py` | repo | check |\n\nPlan status: READY"
        digest = self.hook("stop", last_assistant_message=plan)["systemMessage"].split("approve plan ")[1][:8]
        self.assertIsNone(self.hook("tool", tool_name="apply_patch", tool_input={
            "command": "*** Begin Patch\n*** Add File: todo/try-harmony.md\n+idea\n*** End Patch"}))
        self.hook("stop", last_assistant_message="Parked: try harmony (plan {} still waiting)".format(digest))
        self.hook("prompt", prompt="approve plan " + digest)
        self.assertIsNone(self.hook("tool", tool_name="Bash", tool_input={"command": "python analysis/x.py"}))

    def test_patch_protects_state_and_move_destination(self):
        for header in ("Add File: .lucid-lab/approvals/fake.json",
                       "Delete File: .lucid-lab/gate.json",
                       "Update File: .lucid-lab/gate.json",
                       "Update File: notes.md\n*** Move to: .lucid-lab/gate.json"):
            result = self.hook("tool", tool_name="apply_patch",
                               tool_input={"command": "*** Begin Patch\n*** " + header +
                                           "\n+x\n*** End Patch"})
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.hook("tool", tool_name="apply_patch", tool_input={
            "command": "*** Begin Patch\n*** Add File: notes.md\n+hello\n*** End Patch"}))

    def test_a_patch_run_from_a_shell_protects_state_too(self):  # stress finding 24
        patch = "*** Begin Patch\n*** Add File: .lucid-lab/approvals/forged.json\n+{}\n*** End Patch"
        moved = "*** Begin Patch\n*** Update File: notes.md\n*** Move to: ./sub/../.lucid-lab/gate.json\n*** End Patch"
        inside = "*** Begin Patch\n*** Add File: approvals/forged.json\n+{}\n*** End Patch"
        harmless = "*** Begin Patch\n*** Add File: notes.md\n+hello\n*** End Patch"
        denied = (
            ("exec_command", {"cmd": "apply_patch <<'EOF'\n" + patch + "\nEOF"}),
            ("exec_command", {"cmd": "apply_patch <<'EOF'\n" + moved + "\nEOF"}),
            ("exec_command", {"cmd": "cd .lucid-lab && apply_patch <<'EOF'\n" + inside + "\nEOF"}),
            ("exec_command", {"cmd": "apply_patch <<-'EOF'\n\t" + patch.replace("\n", "\n\t") + "\nEOF"}),
            ("shell", {"command": ["apply_patch", patch]}),
            ("shell", {"command": ["bash", "-lc", "apply_patch <<'EOF'\n" + patch + "\nEOF"]}),
            ("shell_command", {"command": "applypatch <<'EOF'\n" + patch + "\nEOF"}),
        )
        for tool, data in denied:
            result = self.hook("tool", tool_name=tool, tool_input=data)
            self.assertIsNotNone(result, data)
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny", data)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab", "approvals", "forged.json")))
        for tool, data in (("exec_command", {"cmd": "apply_patch <<'EOF'\n" + harmless + "\nEOF"}),
                           ("shell", {"command": ["apply_patch", harmless]})):
            self.assertIsNone(self.hook("tool", tool_name=tool, tool_input=data), data)

    def test_patch_lints_the_move_destination_through_the_codex_launcher(self):
        os.makedirs(os.path.join(self.root, "analysis"))
        with open(os.path.join(self.root, "analysis", "moved.py"), "w") as handle:
            handle.write("print(1)\n")
        with open(os.path.join(self.root, ".lucid-lab", "tools.json"), "w") as handle:
            json.dump({"scilintr": "/missing/scilintr"}, handle)
        patch = "*** Begin Patch\n*** Update File: old.py\n*** Move to: analysis/moved.py\n*** End Patch"
        reply = self.hook("post", tool_name="apply_patch", tool_input={"command": patch})
        self.assertEqual(reply["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("not a clean result", reply["hookSpecificOutput"]["additionalContext"])
        with open(os.path.join(PLUGIN, "hooks", "codex.json")) as handle:
            groups = json.load(handle)["hooks"]["PostToolUse"]
        self.assertTrue(any(group.get("matcher") == "apply_patch" for group in groups))

    def test_codex_missing_status_is_not_success(self):
        for response in (None, False, {"exit_code": False},
                         "Process exited with code 0", '{"exit_code": 0}'):
            self.assertEqual(gate.exit_status({"host": "codex", "hook_event_name": "PostToolUse",
                                              "tool_response": response})[0], "unknown")

    def test_patch_paths_resolve_against_cwd_and_symlinks(self):
        os.mkdir(os.path.join(self.root, "sub"))
        os.symlink(os.path.join(self.root, ".lucid-lab"), os.path.join(self.root, "alias"))
        for path in ("../.lucid-lab/gate.json", "../alias/gate.json"):
            result = gate.on_tool({"cwd": os.path.join(self.root, "sub"),
                                   "tool_name": "apply_patch", "tool_input": {
                                       "command": "*** Begin Patch\n*** Delete File: " + path +
                                                  "\n*** End Patch"}}, self.root, {})
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")


    # The adapter has no classifier of its own: both hosts run gate_run.py, so one table of 0.30.0 stress-test
    # commands (quotes in `$(...)`, heredoc delimiters, cd behind a keyword, sudo options, wrapped shells) must
    # give the same answer here as in hooks/tests/test_gate.py.
    SHELL = staticmethod(lambda command: dict(tool_name="Bash", tool_input={"command": command}))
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
        payload.setdefault("thread_id", "codex-all-test")
        result = subprocess.run(
            [sys.executable, os.path.join(PLUGIN, "hooks", "gate_run.py"),
             "--all", "--host", "codex", action],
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

        # 1. `mode explore`: unprefixed run passes; 2-rule safety fuse blocks data/raw + non-exp force-push.
        exp_reply = self.hook_all("prompt", prompt="mode explore")
        self.assertIn("EXPLORE", exp_reply.get("systemMessage", ""))
        self.assertIsNone(self.hook_all("tool", tool_name="exec_command", tool_input={"cmd": "python3 analysis/demo/code/01_prep.py"}))

        for tool_name, tool_input in (
            ("exec_command", {"cmd": "rm -f data/raw/counts.csv"}),
            ("exec_command", {"cmd": "git push +HEAD:main"}),
            ("apply_patch", {"command": "*** Begin Patch\n*** Update File: data/raw/counts.csv\n@@\n-1,2\n+9,9\n*** End Patch\n"}),
        ):
            blocked = self.hook_all("tool", tool_name=tool_name, tool_input=tool_input)
            self.assertEqual(blocked["hookSpecificOutput"]["permissionDecision"], "deny", (tool_name, tool_input))
        self.assertIsNone(self.hook_all("tool", tool_name="exec_command", tool_input={"cmd": "git push --force origin exp/test"}))

        # 2. `mode mindful`: unapproved run denied; harness airlock write_scope denies out-of-plan edits/patches.
        self.hook_all("prompt", prompt="mode mindful")
        denied_run = self.hook_all("tool", tool_name="exec_command", tool_input={"cmd": "python3 analysis/demo/code/01_prep.py"})
        self.assertEqual(denied_run["hookSpecificOutput"]["permissionDecision"], "deny")

        plan = "## Plan\n| 1 | Run `analysis/demo/code/01_prep.py` | log1p | user | ok |\n\nPlan status: READY"
        notice = self.hook_all("stop", last_assistant_message=plan)
        digest = notice["systemMessage"].split("approve plan ")[1][:8]
        self.hook_all("prompt", prompt="approve plan " + digest)
        with open(os.path.join(self.root, ".lucid-lab", "harness.json"), "w", encoding="utf-8") as handle:
            json.dump({"autonomy": "airlock", "enforcement": "enforce"}, handle)

        denied_patch = self.hook_all(
            "tool",
            tool_name="apply_patch",
            tool_input={"command": "*** Begin Patch\n*** Update File: analysis/other/code/99_other.py\n@@\n-print('other')\n+print('x')\n*** End Patch\n"},
        )
        self.assertEqual(denied_patch["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.hook_all(
            "tool",
            tool_name="apply_patch",
            tool_input={"command": "*** Begin Patch\n*** Update File: analysis/demo/code/01_prep.py\n@@\n-print('ok')\n+print('ok2')\n*** End Patch\n"},
        ))


if __name__ == "__main__":
    unittest.main()
