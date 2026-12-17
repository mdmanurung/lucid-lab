"""Tests for unified hook runtime (hooks/runtime.py), mx CLI (hooks/mx),
explore on|off typed commands, and gate.json presets.

Run: python3.12 hooks/tests/test_runtime_and_cli.py
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
MX = os.path.join(HOOKS, "mx")

if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)

import cli  # noqa: E402
import gate  # noqa: E402
import loop_guard  # noqa: E402
import runtime  # noqa: E402


class RuntimeTests(unittest.TestCase):
    def test_normalize_event_hosts(self):
        codex = runtime.normalize_event(
            {"thread_id": "t-1", "tool_name": "exec_command", "tool_input": {"cmd": ["echo", "hi"]}},
            host="codex",
            action="tool",
        )
        self.assertEqual(codex["session_id"], "t-1")
        self.assertEqual(codex["tool_name"], "Bash")
        self.assertEqual(codex["tool_input"]["command"], "echo hi")

        opencode = runtime.normalize_event(
            {"tool_name": "write", "tool_input": {"filePath": "a.py"}, "status": "error", "error": "boom"},
            host="opencode",
            action="post",
        )
        self.assertEqual(opencode["tool_name"], "Write")
        self.assertEqual(opencode["tool_input"]["file_path"], "a.py")
        self.assertEqual(opencode["hook_event_name"], "PostToolUseFailure")

    def test_merge_replies_precedence_and_join(self):
        deny_reply = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}}
        other = {"systemMessage": "note"}
        self.assertIs(runtime.merge_replies(other, deny_reply), deny_reply)

        block_reply = {"decision": "block", "reason": "stop here"}
        self.assertEqual(runtime.merge_replies(other, block_reply)["decision"], "block")

        merged = runtime.merge_replies(
            {"systemMessage": "first", "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "c1"}},
            {"systemMessage": "second", "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "c2"}},
        )
        self.assertEqual(merged["systemMessage"], "first\n\nsecond")
        self.assertEqual(merged["hookSpecificOutput"]["additionalContext"], "c1\n\nc2")

    def test_resolve_session_id_priority(self):
        env = {
            "MX_SESSION_ID": "mx-1",
            "CLAUDE_CODE_SESSION_ID": "cc-1",
            "ANTIGRAVITY_CONVERSATION_ID": "ag-1",
        }
        self.assertEqual(runtime.resolve_session_id({"session_id": "ev-1"}, env=env), "ev-1")
        self.assertEqual(runtime.resolve_session_id({}, env=env), "mx-1")
        self.assertEqual(runtime.resolve_session_id({}, env={"ANTIGRAVITY_CONVERSATION_ID": "ag-1"}), "ag-1")

    def test_pre_init_where_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".living"))
            os.makedirs(os.path.join(root, "analysis", "demo", "code"))
            with open(os.path.join(root, "analysis", "demo", "DEMO.md"), "w", encoding="utf-8") as fh:
                fh.write("# Demo\n\n## Objective\nCheck pre-init card.\n")
            res = runtime.run_lifecycle("prompt", {"cwd": os.path.join(root, "analysis", "demo"), "prompt": "where"}, host="claude")
            self.assertEqual(res.get("decision"), "block")
            self.assertIn("Check pre-init card", res.get("reason", ""))
            self.assertFalse(os.path.exists(os.path.join(root, ".mycelium-extra")))


class PresetAndTypedCommandTests(unittest.TestCase):
    def test_presets_apply_defaults_and_allow_overrides(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".mycelium-extra"))
            gate_path = os.path.join(root, ".mycelium-extra", "gate.json")

            with open(gate_path, "w", encoding="utf-8") as fh:
                json.dump({"preset": "strict"}, fh)
            strict = gate.load_config(root)
            self.assertTrue(strict["confirm_writes"])
            self.assertEqual(strict["lint_before_run"], "block")
            self.assertTrue(strict["lint_before_stop"])
            self.assertEqual(loop_guard.loops_mode(root), "block")

            with open(gate_path, "w", encoding="utf-8") as fh:
                json.dump({"preset": "strict", "loops": "warn"}, fh)
            self.assertEqual(loop_guard.loops_mode(root), "warn")

            with open(gate_path, "w", encoding="utf-8") as fh:
                json.dump({"preset": "minimal"}, fh)
            minimal = gate.load_config(root)
            self.assertFalse(minimal["pin_scripts"])
            self.assertFalse(minimal["card_lint"])
            self.assertFalse(minimal["card_coverage"])
            self.assertFalse(minimal["lint_on_write"])
            self.assertEqual(loop_guard.loops_mode(root), "off")

    def test_explore_on_and_off_commands(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".mycelium-extra"))
            with open(os.path.join(root, ".mycelium-extra", "gate.json"), "w", encoding="utf-8") as fh:
                json.dump({}, fh)
            ev_on = {"cwd": root, "session_id": "s-1", "prompt": "explore on"}
            reply_on = runtime.run_lifecycle("prompt", ev_on, host="claude")
            self.assertIn("exploratory runs allowed", reply_on.get("systemMessage", ""))
            grant = gate.grant_path(root, "s-1")
            self.assertTrue(os.path.isfile(grant))

            ev_off = {"cwd": root, "session_id": "s-1", "prompt": "explore off"}
            reply_off = runtime.run_lifecycle("prompt", ev_off, host="claude")
            self.assertIn("no longer allowed", reply_off.get("systemMessage", ""))
            self.assertFalse(os.path.isfile(grant))


class MxCliTests(unittest.TestCase):
    def run_mx(self, *args, cwd=None):
        return subprocess.run(
            [MX, *args],
            cwd=cwd or REPO,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_help_and_where_skills(self):
        res = self.run_mx("--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("usage: mx <command>", res.stdout)
        self.assertIn("verify", res.stdout)

        skills = self.run_mx("where", "--skills", "--repo", REPO)
        self.assertEqual(skills.returncode, 0, skills.stderr)
        self.assertIn("## I lost track", skills.stdout)

    def test_init_preset_and_verify_subcommands(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            os.makedirs(os.path.join(root, "analysis"))
            dry = self.run_mx("init", "--dry-run", "--root", root)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, ".mycelium-extra", "gate.json")))

            init_res = self.run_mx("init", "--preset", "strict", "--root", root)
            self.assertEqual(init_res.returncode, 0, init_res.stderr)
            with open(os.path.join(root, ".mycelium-extra", "gate.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), {"preset": "strict"})

            vlist = self.run_mx("verify", "list", "--repo", root)
            self.assertEqual(vlist.returncode, 0, vlist.stderr)

        mhelp = self.run_mx("verify", "manuscript", "--help")
        self.assertEqual(mhelp.returncode, 0, mhelp.stderr)
        self.assertIn("--config", mhelp.stdout)


if __name__ == "__main__":
    unittest.main()
