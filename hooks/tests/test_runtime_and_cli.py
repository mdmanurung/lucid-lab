"""Tests for unified hook runtime (hooks/runtime.py), mx CLI (hooks/ll),
explore on|off typed commands, and gate.json presets.

Run: python3.12 hooks/tests/test_runtime_and_cli.py
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
MX = os.path.join(HOOKS, "ll")

if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)

import cli  # noqa: E402
import gate  # noqa: E402
import gate_run  # noqa: E402
import loop_guard  # noqa: E402
import resume_run  # noqa: E402
import runtime  # noqa: E402
import task_track  # noqa: E402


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
            "LL_SESSION_ID": "mx-1",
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
            self.assertFalse(os.path.exists(os.path.join(root, ".lucid-lab")))

    def test_pre_init_mode_status_preview_and_switch_refusal_writes_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".living"))
            for cmd, expected in (
                ("mode status", "not initialized"),
                ("mode preview", "not initialized"),
                ("mode explore", "/lucid-lab:init"),
                ("mode mindful", "/lucid-lab:init"),
            ):
                res = runtime.run_lifecycle("prompt", {"cwd": root, "session_id": "s-pre", "prompt": cmd}, host="claude")
                self.assertEqual(res.get("decision"), "block", (cmd, res))
                self.assertIn(expected, res.get("reason", ""), (cmd, res))
            self.assertFalse(os.path.exists(os.path.join(root, ".lucid-lab")))

    def test_cd_folders_and_patch_target_root_discovery(self):
        with tempfile.TemporaryDirectory() as parent:
            repo = os.path.join(parent, "proj")
            os.makedirs(os.path.join(repo, ".lucid-lab"))
            with open(os.path.join(repo, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
                json.dump({}, fh)
            for ev in (
                {"cwd": parent, "tool_name": "Bash", "tool_input": {"command": "true && cd proj && snakemake"}},
                {"cwd": parent, "tool_name": "Bash", "tool_input": {"command": "if true; then cd proj; snakemake; fi"}},
                {"cwd": parent, "tool_name": "apply_patch", "tool_input": {
                    "patchText": "*** Begin Patch\n*** Update File: proj/analysis/fit.py\n@@\n-1\n+2\n*** End Patch\n"
                }},
            ):
                self.assertEqual(gate_run.event_root(ev), repo, ev)
                self.assertEqual(runtime.find_gate_root(parent, ev), repo, ev)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def gated(self):
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)

    def test_writes_into_the_pre_rename_state_folder_are_denied(self):
        self.gated()
        for name, tool_input in (("Write", {"file_path": ".mycelium-extra/approvals/x.json"}),
                                 ("Bash", {"command": "echo {} > .mycelium-extra/receipts.jsonl"})):
            reply = runtime.run_lifecycle("tool", {"cwd": self.root, "tool_name": name, "tool_input": tool_input})
            self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny", name)

    def test_a_legacy_only_repository_denies_a_forging_write_only(self):
        os.makedirs(os.path.join(self.root, ".mycelium-extra"))
        with open(os.path.join(self.root, ".mycelium-extra", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        event = {"cwd": self.root, "tool_name": "Write", "tool_input": {"file_path": ".mycelium-extra/off.json"}}
        self.assertEqual(gate_run.legacy_reply("tool", event)["hookSpecificOutput"]["permissionDecision"], "deny")
        event["tool_input"] = {"file_path": "notes.md"}
        self.assertNotIn("hookSpecificOutput", gate_run.legacy_reply("tool", event))

    def test_session_start_names_an_old_plugin_in_a_pre_rename_repository(self):
        os.makedirs(os.path.join(self.root, ".mycelium-extra"))
        with open(os.path.join(self.root, ".mycelium-extra", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        with open(os.path.join(home.name, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"enabledPlugins": {"mycelium@mycelium": True}}, fh)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": home.name, "CODEX_HOME": home.name}):
            reply = runtime.run_lifecycle("start", {"cwd": self.root})
        self.assertIn("mycelium@mycelium is still installed", reply["systemMessage"])

    def test_overrun_after_a_silent_gate_still_reaches_on_error(self):
        self.gated()
        for action, slow in (("tool", loop_guard), ("tool", task_track), ("stop", task_track)):
            with mock.patch.object(gate, "handle_event", return_value=None), \
                    mock.patch.object(loop_guard, "handle_event", return_value=None), \
                    mock.patch.object(task_track, "handle_event", return_value=None), \
                    mock.patch.object(slow, "handle_event", side_effect=gate_run.Overrun("too slow")):
                with self.assertRaises(gate_run.Overrun):
                    runtime.run_lifecycle(action, {"cwd": self.root, "tool_name": "Edit",
                                                   "tool_input": {"file_path": "a"}})

    def test_nested_state_folder_keeps_the_repository_as_tracker_root(self):
        nested = os.path.join(self.root, "analysis")
        os.makedirs(os.path.join(nested, ".lucid-lab"))
        self.assertEqual(task_track.find_root(nested), self.root)
        with mock.patch.object(task_track, "handle_event", return_value=None) as tracker:
            runtime.run_lifecycle("post", {"cwd": nested, "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertEqual(tracker.call_args[0][2], self.root)

    def test_codex_still_refuses_a_write_into_the_task_log(self):
        reply = runtime.run_lifecycle(
            "tool", {"cwd": self.root, "tool_name": "exec_command",
                     "tool_input": {"cmd": "echo x >> .lucid-lab/tasks/a.log.jsonl"}}, host="codex")
        self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_ll_handoff_request_finds_the_resume_root(self):
        os.makedirs(os.path.join(self.root, "sub"))
        event = {"tool_input": {"command": "hooks/ll handoff request"}}
        self.assertEqual(runtime.find_resume_root(os.path.join(self.root, "sub"), event), self.root)

    def test_tracker_is_off_on_codex(self):
        for host, expected in (("codex", 0), (None, 1)):
            with mock.patch.object(task_track, "handle_event", return_value=None) as tracker:
                runtime.run_lifecycle("post", {"cwd": self.root, "tool_name": "exec_command",
                                               "tool_input": {"cmd": "touch a"}}, host=host)
            self.assertEqual(tracker.call_count, expected, host)

    def test_later_overrun_keeps_the_gate_stop_block(self):
        self.gated()
        block = {"decision": "block", "reason": "gate says no"}
        with mock.patch.object(gate, "handle_event", return_value=block), \
                mock.patch.object(loop_guard, "handle_event", return_value=None), \
                mock.patch.object(task_track, "handle_event", side_effect=gate_run.Overrun("too slow")):
            reply = runtime.run_lifecycle("stop", {"cwd": self.root})
        self.assertEqual(reply["decision"], "block")
        self.assertIn("task tracker check did not finish", reply["systemMessage"])
        with open(os.path.join(self.root, ".lucid-lab", "gate-errors.jsonl"), encoding="utf-8") as fh:
            self.assertIn("task tracker check did not finish", fh.read())

    def test_block_survives_an_overrun_without_a_gate(self):
        block = {"decision": "block", "reason": "open task"}
        with mock.patch.object(resume_run, "handle_event", return_value=block), \
                mock.patch.object(runtime, "find_resume_root", return_value=self.root), \
                mock.patch.object(task_track, "handle_event", side_effect=gate_run.Overrun("too slow")):
            reply = runtime.run_lifecycle("stop", {"cwd": self.root})
        self.assertEqual(reply["decision"], "block")

    def test_gate_overrun_still_propagates(self):
        self.gated()
        with mock.patch.object(gate, "handle_event", side_effect=gate_run.Overrun("too slow")):
            with self.assertRaises(gate_run.Overrun):
                runtime.run_lifecycle("stop", {"cwd": self.root})

    def test_decode_errors_become_unreadable(self):
        with self.assertRaises(runtime.Unreadable):
            runtime.run_lifecycle("tool", {"cwd": self.root, "tool_name": "exec_command", "tool_input": "x"},
                                  host="codex")
        with self.assertRaises(runtime.Unreadable):
            runtime.run_lifecycle("tool", {"cwd": self.root, "tool_name": 5}, host="codex")


class PresetAndTypedCommandTests(unittest.TestCase):
    def test_presets_apply_defaults_and_allow_overrides(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".lucid-lab"))
            gate_path = os.path.join(root, ".lucid-lab", "gate.json")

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
            os.makedirs(os.path.join(root, ".lucid-lab"))
            with open(os.path.join(root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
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
        self.assertIn("usage: ll <command>", res.stdout)
        self.assertIn("verify", res.stdout)

        with tempfile.TemporaryDirectory() as elsewhere:  # a user project has no skills/ folder
            skills = self.run_mx("where", "--skills", cwd=elsewhere)
        self.assertEqual(skills.returncode, 0, skills.stderr)
        self.assertIn("## I lost track", skills.stdout)

    def test_string_exit_message_reaches_stderr(self):
        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, "boom.py")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write("import sys\nsys.exit('verify: boom')\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli._run_script(script, []), 1)
        self.assertIn("verify: boom", err.getvalue())

    def test_init_preset_and_verify_subcommands(self):
        with tempfile.TemporaryDirectory() as root:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            os.makedirs(os.path.join(root, "analysis"))
            dry = self.run_mx("init", "--dry-run", "--root", root)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertFalse(os.path.exists(os.path.join(root, ".lucid-lab", "gate.json")))

            init_res = self.run_mx("init", "--preset", "strict", "--root", root)
            self.assertEqual(init_res.returncode, 0, init_res.stderr)
            with open(os.path.join(root, ".lucid-lab", "gate.json"), encoding="utf-8") as fh:
                saved = json.load(fh)
            # only the name: a written key would override the preset after a hand edit
            self.assertEqual(saved, {"preset": "strict"})

            vlist = self.run_mx("verify", "list", "--repo", root)
            self.assertEqual(vlist.returncode, 0, vlist.stderr)

        mhelp = self.run_mx("verify", "manuscript", "--help")
        self.assertEqual(mhelp.returncode, 0, mhelp.stderr)
        self.assertIn("--config", mhelp.stdout)


if __name__ == "__main__":
    unittest.main()
