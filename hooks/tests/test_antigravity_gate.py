"""Tests for the native Antigravity plugin manifests and lifecycle hook adapter."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOK = os.path.join(REPO, "hooks", "antigravity.py")
PY_SH = os.path.join(REPO, "hooks", "py.sh")
RESUME = os.path.join(REPO, "hooks", "resume_run.py")
TREE = os.path.join(REPO, "skills", "iterate", "scripts", "tree.py")
SCRIPTS_DIR = os.path.join(REPO, "skills", "core", "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import antigravity_app_store as app_store  # noqa: E402


def _pb_varint(n):
    out = bytearray()
    while n >= 0x80:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n)
    return bytes(out)


def _pb_field_varint(num, val):
    return _pb_varint((num << 3) | 0) + _pb_varint(val)


def _pb_field_bytes(num, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return _pb_varint((num << 3) | 2) + _pb_varint(len(data)) + data


def build_cli_store_db(home, cid, step_idx, command, cwd, exit_code=0, call_id="call-store-1"):
    """Write a minimal Antigravity CLI conversation SQLite DB in the observed RunCommand wire shape."""
    folder = os.path.join(home, ".gemini", "antigravity-cli", "conversations")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    db_path = os.path.join(folder, cid + ".db")
    sandbox_msg = _pb_field_varint(1, 1)
    run_cmd_msg = (
        _pb_field_varint(1, exit_code)
        + _pb_field_bytes(3, sandbox_msg)
        + _pb_field_bytes(6, command)
        + _pb_field_bytes(7, cwd)
    )
    typed_msg = _pb_field_bytes(1, app_store.RUN_COMMAND_TYPE) + _pb_field_bytes(2, run_cmd_msg)
    block_msg = _pb_field_bytes(1, command) + _pb_field_bytes(2, cwd) + _pb_field_varint(3, exit_code)
    term_msg = _pb_field_bytes(10, _pb_field_bytes(3, block_msg))
    response_msg = _pb_field_bytes(3, term_msg) + _pb_field_bytes(6, typed_msg)
    args_json = json.dumps({"CommandLine": command, "WaitMsBeforeAsync": 5000, "toolSummary": "test"})
    tool_call_msg = (
        _pb_field_bytes(1, call_id)
        + _pb_field_bytes(2, "run_command")
        + _pb_field_bytes(3, args_json)
    )
    origin_msg = _pb_field_varint(2, step_idx) + _pb_field_bytes(4, cid)
    metadata_msg = (
        _pb_field_bytes(4, tool_call_msg)
        + _pb_field_bytes(8, b"")
        + _pb_field_bytes(20, origin_msg)
        + _pb_field_varint(38, app_store.TOOL_SOURCE_BUILTIN)
    )
    step_payload = (
        _pb_field_varint(1, app_store.STEP_GENERIC)
        + _pb_field_varint(4, app_store.STATUS_DONE)
        + _pb_field_bytes(5, metadata_msg)
        + _pb_field_bytes(140, _pb_field_bytes(2, response_msg))
    )
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA user_version = 1")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS steps "
            "(idx INTEGER PRIMARY KEY, step_type INTEGER, status INTEGER, step_payload BLOB, step_format INTEGER)"
        )
        conn.execute(
            "INSERT OR REPLACE INTO steps (idx, step_type, status, step_payload, step_format) VALUES (?, ?, ?, ?, ?)",
            (step_idx, app_store.STEP_GENERIC, app_store.STATUS_DONE, step_payload, app_store.STEP_FORMAT),
        )
        conn.commit()
    finally:
        conn.close()
    os.chmod(db_path, 0o600)
    return db_path


class AntigravityPluginTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(shutil.rmtree, self.root, True)
        self.cid = "11111111-2222-3333-4444-555555555555"
        self.art_dir = os.path.join(self.home, ".gemini", "antigravity-cli", "brain", self.cid)
        os.makedirs(self.art_dir, exist_ok=True)
        self.transcript = os.path.join(self.art_dir, "transcript.jsonl")
        self.transcript_full = os.path.join(self.art_dir, "transcript_full.jsonl")
        os.makedirs(os.path.join(self.root, ".lucid-lab"), exist_ok=True)
        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True}))
        self.write("analysis/a/fit.py", "print('ok')\n")
        self.write("analysis/a/data.csv", "x\n1\n")

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def write_transcript(self, records, path=None):
        target = path or self.transcript_full
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            for rec in records:
                handle.write(json.dumps(rec) + "\n")

    def env(self, extra=None):
        e = dict(os.environ, HOME=self.home, LUCID_LAB_PYTHON=sys.executable)
        e.pop("CLAUDE_CODE_SESSION_ID", None)
        e.pop("ANTIGRAVITY_CONVERSATION_ID", None)
        if extra:
            e.update(extra)
        return e

    def run_hook(self, event_name, payload, extra_env=None):
        base = {
            "conversationId": self.cid,
            "cwd": self.root,
            "workspacePaths": [self.root],
            "transcriptPath": self.transcript,
            "artifactDirectoryPath": self.art_dir,
            "hookEventName": event_name,
        }
        base.update(payload)
        proc = subprocess.run(
            [sys.executable, HOOK, event_name],
            input=json.dumps(base),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            env=self.env(extra_env),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip() or "{}")

    def receipts(self):
        path = os.path.join(self.root, ".lucid-lab", "receipts.jsonl")
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def test_a_repository_with_only_the_pre_rename_gate_json_is_reported(self):
        os.rename(os.path.join(self.root, ".lucid-lab"), os.path.join(self.root, ".mycelium-extra"))
        call = {"toolCall": {"name": "run_command", "args": {"CommandLine": "ls", "Cwd": self.root}}}
        self.assertEqual(self.run_hook("PreToolUse", call)["decision"], "allow")
        note = json.dumps(self.run_hook("PreInvocation", {"invocationNum": 0}))
        self.assertIn("approval gate is OFF", note)
        call["toolCall"]["args"]["CommandLine"] = "echo x > .mycelium-extra/off.json"
        self.assertEqual(self.run_hook("PreToolUse", call)["decision"], "deny")
        self.write(".mycelium-extra/gate.json", json.dumps({"on_error": "deny"}))
        call["toolCall"]["args"]["CommandLine"] = "ls"
        self.assertEqual(self.run_hook("PreToolUse", call)["decision"], "deny")

    def test_manifests_and_agy_plugin_validate(self):
        with open(os.path.join(REPO, "plugin.json"), encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["name"], "lucid-lab")
        self.assertEqual(manifest["skills"], ["./skills"])
        with open(os.path.join(REPO, "hooks.json"), encoding="utf-8") as handle:
            hooks = json.load(handle)
        spec = hooks["lucid-lab"]
        for flat in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
            self.assertIsInstance(spec[flat], list)
            self.assertIn("command", spec[flat][0])
        for grouped in ("PreToolUse", "PostToolUse"):
            self.assertIsInstance(spec[grouped], list)
            self.assertIn("matcher", spec[grouped][0])
            self.assertIn("hooks", spec[grouped][0])
            for tool in ("swarm", "run_workflow", "invoke_subagent", "schedule"):
                self.assertIn(tool, spec[grouped][0]["matcher"])
        agy = shutil.which("agy")
        if agy:
            proc = subprocess.run(
                [agy, "plugin", "validate", REPO, "--json"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            report = json.loads(proc.stdout)
            self.assertEqual(report["components"]["skills"], 24)
            self.assertGreaterEqual(report["components"]["hooks"], 1)
            errors = [f for f in report.get("findings", []) if f.get("severity") == "error"]
            self.assertEqual(errors, [])

    def test_full_approval_lifecycle_and_transcript_full_preference(self):
        # 1. Unapproved run_command is denied with strict PreToolUse keys.
        deny_out = self.run_hook("PreToolUse", {
            "stepIdx": 2,
            "toolCall": {"id": "c1", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        self.assertEqual(set(deny_out), {"decision", "reason"})
        self.assertEqual(deny_out["decision"], "deny")

        # 2. Plan in transcript_full.jsonl (transcript.jsonl is truncated!).
        plan = (
            "**Objective.** Fit model.\n\n"
            "Inputs: analysis/a/data.csv\n"
            "Outputs: analysis/a/out.csv\n\n"
            "| # | Step | Choice | Source | Validation |\n"
            "|---|---|---|---|---|\n"
            "| 1 | Run `analysis/a/fit.py` | default | user | ok |\n\n"
            "Plan status: READY\n"
        )
        self.write_transcript([{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\nplan it\n</USER_REQUEST>"},
                               {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
                                "content": "<truncated"}], path=self.transcript)
        self.write_transcript([{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\nplan it\n</USER_REQUEST>"},
                               {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
                                "content": plan}], path=self.transcript_full)

        post_inv = self.run_hook("PostInvocation", {"invocationNum": 0, "initialNumSteps": 1})
        self.assertIn("injectSteps", post_inv)
        card_step = post_inv["injectSteps"][-1]["systemMessage"]
        self.assertEqual(card_step["systemMessage"], "")
        self.assertIn("approve", card_step["metadata"]["user_markdown"])
        self.assertIn("```text", card_step["metadata"]["user_markdown"])

        # Stop deduplicates the already-processed PostInvocation step.
        self.assertEqual(self.run_hook("Stop", {"terminationReason": "NO_TOOL_CALL"}), {})

        # 3. Gate-only command `where` terminates before model call.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan it\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nwhere\n</USER_REQUEST>"},
        ])
        where_out = self.run_hook("PreInvocation", {"invocationNum": 0, "initialNumSteps": 3, "lastUserInput": "where"})
        self.assertEqual(where_out.get("terminationBehavior"), "terminate")
        self.assertIn("metadata", where_out["injectSteps"][0]["systemMessage"])

        # 4. Explicit USER_EXPLICIT `approve` approves the plan.
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan it\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nwhere\n</USER_REQUEST>"},
            {"step_index": 3, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\napprove\n</USER_REQUEST>"},
        ])
        app_out = self.run_hook("PreInvocation", {"invocationNum": 0, "initialNumSteps": 4, "lastUserInput": "approve"})
        self.assertIn("approved", app_out["injectSteps"][0]["systemMessage"]["systemMessage"])

        # 5. Now run_command (even with omitted toolCall.id on IDE!) is allowed and recorded.
        allow_out = self.run_hook("PreToolUse", {
            "stepIdx": 5,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        self.assertEqual(allow_out, {"decision": "allow"})

        self.write_transcript([
            {"step_index": 3, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\napprove\n</USER_REQUEST>"},
            {"step_index": 5, "source": "MODEL", "type": "GENERIC", "status": "DONE", "exit_code": 0,
             "content": "Command exited with code 0.\n\nCommand output:\nok\n"},
        ])
        post_out = self.run_hook("PostToolUse", {
            "stepIdx": 5,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        self.assertEqual(post_out, {})
        recs = self.receipts()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["host"], "antigravity")
        self.assertEqual(recs[0]["exit_status"], 0)
        self.assertEqual(recs[0]["exit_source"], "response")

    def test_stop_fallback_pins_plan_without_post_invocation(self):
        plan = (
            "**Objective.** Fit.\n\nOutputs: analysis/a/out.csv\n\n"
            "| # | Step | Choice | Source | Validation |\n|---|---|---|---|---|\n"
            "| 1 | Run `analysis/a/fit.py` | default | user | ok |\n\nPlan status: READY\n"
        )
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\ngo\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
        ])
        self.assertEqual(self.run_hook("Stop", {"terminationReason": "NO_TOOL_CALL"}), {})
        pending_file = os.path.join(self.root, ".lucid-lab", "pending", self.cid + ".json")
        self.assertTrue(os.path.isfile(pending_file))

    def test_exit_status_invariants_and_cli_store_fallback(self):
        plan = (
            "**Objective.** Fit.\n\nOutputs: analysis/a/out.csv\n\n"
            "| # | Step | Choice | Source | Validation |\n|---|---|---|---|---|\n"
            "| 1 | Run `analysis/a/fit.py` | default | user | ok |\n\nPlan status: READY\n"
        )
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\ngo\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
        ])
        self.run_hook("PostInvocation", {"invocationNum": 0, "initialNumSteps": 1})
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\ngo\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
            {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\napprove\n</USER_REQUEST>"},
        ])
        self.run_hook("PreInvocation", {"invocationNum": 0, "initialNumSteps": 3, "lastUserInput": "approve"})

        # Case A: DONE exit_code 7 in transcript
        self.write_transcript([
            {"step_index": 4, "source": "MODEL", "type": "GENERIC", "status": "DONE", "exit_code": 7, "content": "err"}
        ])
        self.run_hook("PostToolUse", {
            "stepIdx": 4,
            "toolCall": {"id": "c4", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        # Case B: RUNNING -> unknown + background
        self.write_transcript([
            {"step_index": 5, "source": "MODEL", "type": "GENERIC", "status": "RUNNING", "content": "running"}
        ])
        self.run_hook("PostToolUse", {
            "stepIdx": 5,
            "toolCall": {"id": "c5", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        # Case C: Missing exit_code in transcript, resolved from CLI SQLite store
        self.write_transcript([])
        build_cli_store_db(self.home, self.cid, 6, "python analysis/a/fit.py", self.root, exit_code=0, call_id="c6")
        self.run_hook("PostToolUse", {
            "stepIdx": 6,
            "toolCall": {"id": "c6", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        # Case D: Missing exit_code in transcript AND no store record -> unknown (NEVER 0!)
        self.run_hook("PostToolUse", {
            "stepIdx": 7,
            "toolCall": {"id": "c7", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        # Case E: PostToolUse with error -> PostToolUseFailure ("failed")
        self.run_hook("PostToolUse", {
            "stepIdx": 8,
            "error": "command timed out",
            "toolCall": {"id": "c8", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })

        recs = self.receipts()
        self.assertEqual([r["exit_status"] for r in recs], [7, "unknown", 0, "unknown", "unknown"])

    def test_subagent_and_midturn_wakeup_cannot_inject_approve(self):
        plan = (
            "**Objective.** Fit.\n\nOutputs: analysis/a/out.csv\n\n"
            "| # | Step | Choice | Source | Validation |\n|---|---|---|---|---|\n"
            "| 1 | Run `analysis/a/fit.py` | default | user | ok |\n\nPlan status: READY\n"
        )
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nhi\n</USER_REQUEST>"},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": plan},
        ])
        self.run_hook("PostInvocation", {"invocationNum": 0, "initialNumSteps": 1})

        # invocationNum == 1 with lastUserInput="approve" must NOT approve
        self.run_hook("PreInvocation", {"invocationNum": 1, "initialNumSteps": 2, "lastUserInput": "approve"})
        # Subagent transcript without USER_EXPLICIT USER_INPUT with invocationNum == 0 must NOT approve
        sub_transcript = os.path.join(self.art_dir, "sub", "transcript_full.jsonl")
        self.write_transcript([{"step_index": 0, "source": "MODEL", "type": "GENERIC", "content": "subagent"}],
                              path=sub_transcript)
        self.run_hook("PreInvocation", {
            "invocationNum": 0,
            "initialNumSteps": 1,
            "lastUserInput": "approve",
            "transcriptPath": sub_transcript,
        })
        # Still denied!
        deny_out = self.run_hook("PreToolUse", {
            "stepIdx": 9,
            "toolCall": {"id": "c9", "name": "run_command", "args": {"CommandLine": "python analysis/a/fit.py"}},
        })
        self.assertEqual(deny_out["decision"], "deny")

    def test_state_protection_and_agy_consent_forwarding_denied(self):
        cases = [
            ("write_file", {"Path": ".lucid-lab/gate.json", "Content": "{}"}),
            ("edit_file", {"Path": ".lucid-lab/gate.json", "Target": "{}", "Replacement": "{}"}),
            ("write_to_file", {"TargetFile": ".lucid-lab/gate.json", "CodeContent": "{}"}),
            ("replace_file_content", {"TargetFile": ".lucid-lab/gate.json"}),
            ("multi_replace_file_content", {"TargetFile": ".lucid-lab/gate.json"}),
            ("apply_patch", {"patchText": "*** Update File: .lucid-lab/gate.json\n@@\n-{}\n+{}\n"}),
            ("run_command", {"CommandLine": "rm -rf .lucid-lab"}),
            ("run_command", {"CommandLine": "agy -p approve"}),
            ("run_command", {"CommandLine": "echo 'gate off' | agy -p"}),
        ]
        for idx, (tool_name, args) in enumerate(cases):
            out = self.run_hook("PreToolUse", {"stepIdx": idx, "toolCall": {"name": tool_name, "args": args}})
            self.assertEqual(out["decision"], "deny", (tool_name, args, out))

    def test_queued_post_tool_notice_delivered_on_next_pre_invocation(self):
        # Create a git repo so task_track is active and queues a PostToolUse notice
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True)
        subprocess.run(["git", "-C", self.root, "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", self.root, "config", "user.name", "Tester"], check=True)
        self.write_transcript([{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\nedit analysis file\n</USER_REQUEST>"}])
        self.run_hook("PreInvocation", {"invocationNum": 0, "initialNumSteps": 1, "lastUserInput": "edit analysis file"})
        post = self.run_hook("PostToolUse", {
            "stepIdx": 2,
            "toolCall": {"name": "write_file", "args": {"Path": "analysis/a/new.py", "Content": "x = 1\n"}},
        })
        self.assertEqual(post, {})
        nxt = self.run_hook("PreInvocation", {"invocationNum": 1, "initialNumSteps": 3, "lastUserInput": "edit analysis file"})
        self.assertIn("injectSteps", nxt)
        self.assertIn("Task log E1", nxt["injectSteps"][0]["systemMessage"]["systemMessage"])
        # Drained once
        self.assertEqual(
            self.run_hook("PreInvocation", {"invocationNum": 2, "initialNumSteps": 4, "lastUserInput": "edit analysis file"}),
            {},
        )

    def test_hook_errors_without_a_text_reply_are_shown_next_invocation(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        self.write(".lucid-lab/gate.json", "{}")
        payload = {"conversationId": self.cid, "cwd": self.root, "artifactDirectoryPath": os.path.join(self.root, "art")}
        for name, expected in (("PostToolUse", {}), ("PreToolUse", {"decision": "allow"})):
            out = antigravity.on_error_reply(name, RuntimeError("boom-" + name), payload, self.root)
            self.assertEqual(out, expected)
        state = antigravity.load_state(antigravity.adapter_state_path(payload, self.root, None, None, self.cid))
        notices = " ".join(item["system"] for item in state["queued_notices"])
        self.assertIn("boom-PostToolUse", notices)
        self.assertIn("boom-PreToolUse", notices)

    def test_forward_timeout_uses_what_the_alarm_has_left(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        self.assertEqual([antigravity.forward_timeout(n) for n in (0, 38, 1)], [20, 36, 1])

    def test_later_stop_overrun_keeps_the_gate_block(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        import gate
        import task_track
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True)
        self.write(".lucid-lab/gate.json", "{}")
        payload = {"conversationId": self.cid, "cwd": self.root, "artifactDirectoryPath": os.path.join(self.root, "art")}
        with mock.patch.object(gate, "handle_event", return_value={"decision": "block", "reason": "gate says no"}), \
                mock.patch.object(task_track, "handle_event", side_effect=antigravity.Overrun("too slow")):
            out = antigravity.dispatch_event("Stop", payload)
        self.assertEqual(out, {"decision": "continue", "reason": "gate says no"})
        with open(os.path.join(self.root, ".lucid-lab", "gate-errors.jsonl"), encoding="utf-8") as fh:
            self.assertIn("later Stop checks did not finish", fh.read())

        # With no block to keep, the overrun reaches main, which applies on_error and journals it.
        with mock.patch.object(gate, "handle_event", return_value={}), \
                mock.patch.object(task_track, "handle_event", side_effect=antigravity.Overrun("too slow")):
            with self.assertRaises(antigravity.Overrun):
                antigravity.dispatch_event("Stop", payload)

    def test_loop_guard_handoff_resume_and_task_tracker(self):
        # Loop guard blocks frozen evaluator edit and Stop
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True)
        subprocess.run(["git", "-C", self.root, "config", "user.email", "t@example.com"], check=True)
        subprocess.run(["git", "-C", self.root, "config", "user.name", "Tester"], check=True)
        subprocess.run(["git", "-C", self.root, "add", "."], check=True)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "init"], check=True)
        self.write(".lucid-lab/gate.json", json.dumps({"loops": "block"}))
        self.write("analysis/a/eval.py", "def score(): return 1\n")
        self.write("analysis/a/card.md", "# Benchmark\n\nMetric: acc.\n")
        subprocess.run([sys.executable, TREE, "--analysis", os.path.join(self.root, "analysis/a"),
                        "add", "base", "--kind", "baseline", "--mode", "method",
                        "--run-cmd", "python analysis/a/fit.py",
                        "--readout", "acc", "--repair-cap", "2", "--floor", "2",
                        "--card", "card.md", "--replicates", "3",
                        "--margin", "0.01 acc", "--test-split", "none"],
                       cwd=self.root, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([sys.executable, TREE, "--analysis", os.path.join(self.root, "analysis/a"),
                        "freeze-evaluator", "--file", "eval.py"],
                       cwd=self.root, check=True, stdout=subprocess.DEVNULL)

        deny_eval = self.run_hook("PreToolUse", {
            "stepIdx": 1,
            "toolCall": {"name": "replace_file_content", "args": {"TargetFile": "analysis/a/eval.py"}},
        })
        self.assertEqual(deny_eval["decision"], "deny")
        self.assertIn("hashed evaluator file", deny_eval["reason"])

        deny_task_log = self.run_hook("PreToolUse", {
            "stepIdx": 1,
            "toolCall": {"name": "write_file", "args": {"Path": ".lucid-lab/tasks/fake.json", "Content": "{}"}},
        })
        self.assertEqual(deny_task_log["decision"], "deny")

        stop_cont = self.run_hook("Stop", {"terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        self.assertEqual(stop_cont["decision"], "continue")
        self.assertEqual(self.run_hook("Stop", {"terminationReason": "NO_TOOL_CALL", "continuationActive": True}), {})

        # Handoff-resume chain
        self.write(".lucid-lab/gate.json", json.dumps({}))
        subprocess.run([sys.executable, RESUME, "request"], cwd=self.root, check=True, stdout=subprocess.DEVNULL)
        self.run_hook("PostToolUse", {
            "stepIdx": 2,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "hooks/ll handoff request"}},
        })
        self.write("HANDOFF.md", "# Handoff\n\n## Next action\nRun verify.\n")
        subprocess.run([sys.executable, RESUME, "arm"], cwd=self.root, check=True, stdout=subprocess.DEVNULL)
        new_cid = "99999999-2222-3333-4444-555555555555"
        new_art = os.path.join(self.home, ".gemini", "antigravity-cli", "brain", new_cid)
        os.makedirs(new_art, exist_ok=True)
        res = self.run_hook("PreInvocation", {
            "conversationId": new_cid,
            "artifactDirectoryPath": new_art,
            "transcriptPath": os.path.join(new_art, "transcript.jsonl"),
            "invocationNum": 0,
            "lastUserInput": "continue",
        })
        self.assertIn("handoff-resume", res["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_on_error_deny_without_python_and_with_old_python(self):
        self.write(".lucid-lab/gate.json", json.dumps({"on_error": "deny"}))
        payload = json.dumps({"conversationId": self.cid, "cwd": self.root, "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}})

        # Empty PATH via py.sh / llpy -> strict Antigravity deny
        empty_bin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty_bin, True)
        proc = subprocess.run(
            ["/bin/sh", PY_SH, "--hook", HOOK, "PreToolUse"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            env={"PATH": empty_bin, "HOME": self.home},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        reply = json.loads(proc.stdout)
        self.assertEqual(reply["decision"], "deny")
        self.assertIn("no Python interpreter", reply["reason"])

        # Python 3.6 with LUCID_LAB_REEXEC=1 -> strict deny + gate-errors.jsonl entry
        py36 = "/usr/bin/python3"
        if os.path.isfile(py36):
            proc36 = subprocess.run(
                [py36, HOOK, "PreToolUse"],
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                env={"PATH": empty_bin, "HOME": self.home, "LUCID_LAB_REEXEC": "1"},
            )
            self.assertEqual(proc36.returncode, 0, proc36.stderr)
            reply36 = json.loads(proc36.stdout)
            self.assertEqual(reply36["decision"], "deny")
            with open(os.path.join(self.root, ".lucid-lab", "gate-errors.jsonl"), encoding="utf-8") as handle:
                err_row = json.loads(handle.read().splitlines()[-1])
            self.assertEqual(err_row["host"], "antigravity")
            self.assertEqual(err_row["decision"], "deny")

    def test_gate_corpus_parity_with_claude(self):
        self.write("analysis/a/run.R", "cat('ok\\n')\n")
        gate_run = os.path.join(REPO, "hooks", "gate_run.py")
        commands = [
            "ls",
            "git status",
            "pytest",
            "python analysis/a/fit.py",
            "Rscript analysis/a/run.R",
            "sbatch job.sh",
            "snakemake -j4",
            "cd analysis/a && python fit.py",
            "bash -c 'python analysis/a/fit.py'",
            "LUCID_LAB_EXPLORE=1 python analysis/a/fit.py",
        ]
        for idx, cmd in enumerate(commands):
            claude_in = {"session_id": self.cid, "cwd": self.root, "tool_name": "Bash", "tool_input": {"command": cmd}}
            c_proc = subprocess.run([sys.executable, gate_run, "tool"], input=json.dumps(claude_in),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=self.env())
            self.assertEqual(c_proc.returncode, 0, c_proc.stderr)
            c_out = json.loads(c_proc.stdout.strip() or "{}")
            c_decision = c_out.get("hookSpecificOutput", {}).get("permissionDecision", "allow")
            a_out = self.run_hook("PreToolUse", {"stepIdx": idx, "toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}})
            self.assertEqual(a_out.get("decision"), c_decision, cmd)

        # Grant explore and verify LUCID_LAB_EXPLORE=1 parity flips to allow
        self.write_transcript([{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                                "content": "<USER_REQUEST>\nallow explore\n</USER_REQUEST>"}])
        self.run_hook("PreInvocation", {"invocationNum": 0, "initialNumSteps": 1, "lastUserInput": "allow explore"})
        a_exp = self.run_hook("PreToolUse", {
            "stepIdx": 99,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "LUCID_LAB_EXPLORE=1 python analysis/a/fit.py"}},
        })
        self.assertEqual(a_exp["decision"], "allow")

    def test_stop_skips_when_not_idle_or_abnormal_termination(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        import gate
        self.write(".lucid-lab/gate.json", "{}")
        base_payload = {
            "conversationId": self.cid,
            "cwd": self.root,
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
        }
        with mock.patch.object(gate, "handle_event", return_value={"decision": "block", "reason": "must not fire"}) as mock_gate:
            self.assertEqual(antigravity.dispatch_event("Stop", dict(base_payload, fullyIdle=False)), {})
            self.assertEqual(antigravity.dispatch_event("Stop", dict(base_payload, terminationReason="CANCELLED")), {})
            self.assertEqual(antigravity.dispatch_event("Stop", dict(base_payload, error="request failed")), {})
            mock_gate.assert_not_called()

    def test_post_invocation_and_stop_deduplicate_without_transcript_step(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        import gate
        self.write(".lucid-lab/gate.json", "{}")
        self.write_transcript([])
        msg = "Analysis finished.\n"
        payload = {
            "conversationId": self.cid,
            "cwd": self.root,
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
            "last_assistant_message": msg,
        }
        with mock.patch.object(gate, "handle_event", return_value={"decision": "block", "reason": "fix lint"}) as mock_gate:
            antigravity.dispatch_event("PostInvocation", payload)
            out = antigravity.dispatch_event("Stop", dict(payload, terminationReason="NO_TOOL_CALL"))
            self.assertEqual(mock_gate.call_count, 1)
            self.assertEqual(out, {"decision": "continue", "reason": "fix lint"})

    def test_post_invocation_terminates_on_human_gate_and_stop_skips_terminal_custom_hook(self):
        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        import gate
        import goal_bridge
        self.write(".lucid-lab/gate.json", "{}")
        self.write_transcript([])
        msg = "Draft ready.\n\nPlan status: READY\n"
        payload = {
            "conversationId": self.cid,
            "cwd": self.root,
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
            "last_assistant_message": msg,
        }
        with mock.patch.object(gate, "handle_event", return_value={"decision": "block", "reason": "fix lint"}):
            post_out = antigravity.dispatch_event("PostInvocation", payload)
            self.assertEqual(post_out.get("terminationBehavior"), "terminate")
            self.assertEqual(goal_bridge.load_goal(self.root, self.cid)["state"], "paused_at_gate")
            stop_out = antigravity.dispatch_event("Stop", dict(payload, terminationReason="TERMINAL_CUSTOM_HOOK"))
            self.assertEqual(stop_out, {})

    def test_pretooluse_force_ask_protojson_and_forward_timeout(self):
        out = self.run_hook("PreToolUse", {
            "stepIdx": 5,
            "toolCall": {"id": "c5", "name": "run_command", "args": {"CommandLine": "git reset --hard"}},
        })
        self.assertEqual(out["decision"], "force_ask")
        self.assertEqual(set(out), {"decision", "reason"})

        sys.path.insert(0, os.path.dirname(HOOK))
        import antigravity
        self.write(".living/decisions.md", "# decisions\n")
        payload = {
            "conversationId": self.cid,
            "cwd": self.root,
            "workspacePaths": [self.root],
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
            "stepIdx": 6,
            "toolCall": {"id": "c6", "name": "run_command", "args": {"CommandLine": "git reset --hard"}},
        }
        with (
            mock.patch.object(antigravity, "find_living_roots", return_value=[self.root]),
            mock.patch.object(antigravity, "detect_native_profile", return_value=("antigravity-cli", None)),
            mock.patch.object(antigravity, "remaining_seconds", return_value=7),
            mock.patch.object(antigravity, "forward_mycelium_hook", return_value={"decision": "allow"}) as mock_fwd,
        ):
            merged = antigravity.dispatch_event("PreToolUse", payload)
            self.assertEqual(merged["decision"], "force_ask")
            self.assertEqual(mock_fwd.call_args.kwargs.get("timeout"), 5)

        with (
            mock.patch.object(antigravity, "find_living_roots", return_value=[self.root]),
            mock.patch.object(antigravity, "detect_native_profile", return_value=("antigravity-cli", None)),
            mock.patch.object(antigravity, "remaining_seconds", return_value=7),
            mock.patch.object(antigravity, "forward_mycelium_hook", return_value={"decision": "deny", "reason": "blocked"}) as mock_fwd,
        ):
            merged = antigravity.dispatch_event("PreToolUse", payload)
            self.assertEqual(merged, {"decision": "deny", "reason": "blocked"})
            self.assertEqual(mock_fwd.call_args.kwargs.get("timeout"), 5)

        with (
            mock.patch.object(antigravity, "find_living_roots", return_value=[self.root]),
            mock.patch.object(antigravity, "detect_native_profile", return_value=("antigravity-cli", None)),
            mock.patch.object(antigravity, "remaining_seconds", return_value=14),
            mock.patch.object(antigravity, "forward_mycelium_hook", return_value={}) as mock_fwd,
        ):
            antigravity.dispatch_event("PostToolUse", payload)
            self.assertEqual(mock_fwd.call_args.kwargs.get("timeout"), 12)

    def test_parent_dir_event_root_normalizes_commandline_and_multi_cd(self):
        parent = tempfile.mkdtemp(prefix="ll-ag-parent-")
        self.addCleanup(shutil.rmtree, parent, True)
        repo = os.path.join(parent, "repo")
        os.makedirs(os.path.join(repo, ".lucid-lab"), exist_ok=True)
        os.makedirs(os.path.join(repo, "analysis", "a"), exist_ok=True)
        with open(os.path.join(repo, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as handle:
            json.dump({}, handle)
        with open(os.path.join(repo, "analysis", "a", "fit.py"), "w", encoding="utf-8") as handle:
            handle.write("print('ok')\n")

        # Parent-dir cwd + non-leading `cd` (`true && cd repo && ...`) must resolve repo and deny unapproved runs!
        for idx, cmd in enumerate((
            "true && cd repo && python3 analysis/a/fit.py",
            "true && cd repo && snakemake",
            "(cd /tmp && echo hi) && cd repo && snakemake",
        ), start=1):
            out = self.run_hook("PreToolUse", {
                "cwd": parent,
                "workspacePaths": [],
                "stepIdx": idx,
                "toolCall": {"id": "p-{}".format(idx), "name": "run_command", "args": {"CommandLine": cmd}},
            })
            self.assertEqual(out["decision"], "deny", (cmd, out))

        # `apply_patch` via `patchText` from parent dir targeting `repo/.lucid-lab/gate.json` must resolve & deny!
        patch_out = self.run_hook("PreToolUse", {
            "cwd": parent,
            "workspacePaths": [],
            "stepIdx": 9,
            "toolCall": {
                "id": "p-9",
                "name": "apply_patch",
                "args": {"patchText": "*** Begin Patch\n*** Update File: repo/.lucid-lab/gate.json\n@@\n-{}\n+{}\n*** End Patch\n"},
            },
        })
        self.assertEqual(patch_out["decision"], "deny", patch_out)

    def test_antigravity_full_ready_approve_stop_and_explore_mycelium_silence(self):
        env = dict(
            os.environ,
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e",
        )
        self.write(".living/learnings.md", "# Learnings\n")
        self.write(".living/decisions.md", "# Decisions\n")
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "commit", "-q", "-m", "init"], check=True, env=env)

        # --- Part 1 (P0 #1): Synthetic READY pause -> PreToolUse deny -> approve -> clean Stop (no HANDOFF hijack!) ---
        plan_text = "## Plan\n| 1 | Run `analysis/a/fit.py` | default | user | ok |\n\nPlan status: READY"
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan fit\n</USER_REQUEST>"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": plan_text},
        ])
        post_inv = self.run_hook("PostInvocation", {"initialNumSteps": 1})
        self.assertEqual(post_inv.get("terminationBehavior"), "terminate")
        sys.path.insert(0, os.path.dirname(HOOK))
        import goal_bridge
        rec = goal_bridge.load_goal(self.root, self.cid)
        self.assertTrue(rec.get("synthetic_pause"))
        self.assertEqual(rec.get("state"), "paused_at_gate")

        paused_deny = self.run_hook("PreToolUse", {
            "stepIdx": 2,
            "toolCall": {"id": "c-pause", "name": "run_command", "args": {"CommandLine": "python3 analysis/a/fit.py"}},
        })
        self.assertEqual(paused_deny["decision"], "deny")
        paused_mut_deny = self.run_hook("PreToolUse", {
            "stepIdx": 2,
            "toolCall": {"id": "c-pause-mut", "name": "run_command", "args": {"CommandLine": "touch analysis/a/note.txt"}},
        })
        self.assertEqual(paused_mut_deny["decision"], "deny")
        self.assertIn("paused at human gate", paused_mut_deny["reason"])

        # User replies `approve` -> clears synthetic pause instead of promoting to active goal!
        self.write_transcript([
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nplan fit\n</USER_REQUEST>"},
            {"step_index": 1, "type": "PLANNER_RESPONSE", "content": plan_text},
            {"step_index": 3, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\napprove\n</USER_REQUEST>"},
        ])
        pre_inv = self.run_hook("PreInvocation", {"invocationNum": 0, "lastUserInput": "approve"})
        self.assertNotEqual(pre_inv.get("terminationBehavior"), "terminate")
        self.assertIsNone(goal_bridge.load_goal(self.root, self.cid))

        # Subsequent Stop returns `{}` cleanly (no HANDOFF.md nag, no resume.json).
        self.write_transcript([
            {"step_index": 3, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\napprove\n</USER_REQUEST>"},
            {"step_index": 4, "type": "PLANNER_RESPONSE", "content": "Done running analysis/a/fit.py."},
        ])
        stop_clean = self.run_hook("Stop", {"terminationReason": "NO_TOOL_CALL", "continuationActive": False})
        self.assertEqual(stop_clean, {})
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab", "resume.json")))

        # --- Part 2 (P0 #5): Native `mode explore` silences Mycelium across ALL Antigravity hook entrypoints ---
        self.write_transcript([
            {"step_index": 10, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nmode explore\n</USER_REQUEST>"},
        ])
        exp_inv = self.run_hook("PreInvocation", {"invocationNum": 0, "lastUserInput": "mode explore"})
        self.assertTrue(any("EXPLORE" in str(s) for s in exp_inv.get("injectSteps", [])))

        import antigravity
        base_payload = {
            "conversationId": self.cid,
            "cwd": self.root,
            "workspacePaths": [self.root],
            "artifactDirectoryPath": self.art_dir,
            "transcriptPath": self.transcript,
        }
        with mock.patch.dict(os.environ, {"HOME": self.home}), \
                mock.patch.object(antigravity, "detect_native_profile", return_value=("antigravity", [])), \
                mock.patch.object(antigravity, "forward_mycelium_hook", return_value={"decision": "deny", "reason": "mycelium"}) as mock_fwd:
            self.assertEqual(antigravity.dispatch_event("PreInvocation", dict(base_payload, invocationNum=1)), {})
            self.assertEqual(
                antigravity.dispatch_event("PreToolUse", dict(base_payload, stepIdx=11, toolCall={"id": "e1", "name": "run_command", "args": {"CommandLine": "python3 analysis/a/fit.py"}})),
                {"decision": "allow"},
            )
            self.assertEqual(
                antigravity.dispatch_event("PostToolUse", dict(base_payload, stepIdx=11, toolCall={"id": "e1", "name": "run_command", "args": {"CommandLine": "python3 analysis/a/fit.py"}})),
                {},
            )
            self.assertEqual(
                antigravity.dispatch_event("Stop", dict(base_payload, terminationReason="NO_TOOL_CALL", last_assistant_message="done")),
                {},
            )
            self.assertEqual(
                antigravity.dispatch_event("Stop", dict(base_payload, terminationReason="CANCELLED")),
                {},
            )
            mock_fwd.assert_not_called()

        # Switch back to `mode mindful` -> Mycelium forwarding resumes!
        self.write_transcript([
            {"step_index": 20, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\nmode mindful\n</USER_REQUEST>"},
        ])
        self.run_hook("PreInvocation", {"invocationNum": 0, "lastUserInput": "mode mindful"})
        with mock.patch.dict(os.environ, {"HOME": self.home}), \
                mock.patch.object(antigravity, "detect_native_profile", return_value=("antigravity", [])), \
                mock.patch.object(antigravity, "forward_mycelium_hook", return_value={"decision": "continue", "reason": "update .living/"}) as mock_fwd:
            stop_mindful = antigravity.dispatch_event("Stop", dict(base_payload, terminationReason="NO_TOOL_CALL", last_assistant_message="done"))
            self.assertEqual(mock_fwd.call_count, 1)
            self.assertEqual(stop_mindful.get("decision"), "continue")


if __name__ == "__main__":
    unittest.main()
