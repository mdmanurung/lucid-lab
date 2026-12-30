"""Tests for Wave 3 C4 + C5: shared watchdog deadline threading, unified stateio.safe_session
with legacy read fallbacks, atomic locked state writes, dead gate_run removal, and P2 hook fixes.

Run: ./hooks/llpy hooks/tests/test_watchdog_and_locks.py
"""

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)

import antigravity  # noqa: E402
import companions  # noqa: E402
import focus  # noqa: E402
import gate  # noqa: E402
import gate_run  # noqa: E402
import goal_bridge  # noqa: E402
import guardrails  # noqa: E402
import loop_guard  # noqa: E402
import mode  # noqa: E402
import pinning  # noqa: E402
import prompt_router  # noqa: E402
import resume_run  # noqa: E402
import runtime  # noqa: E402
import stateio  # noqa: E402
import task_track  # noqa: E402
import watchdog  # noqa: E402


class WatchdogAndDeadlineTests(unittest.TestCase):
    def test_remaining_and_expired_contract(self):
        self.assertEqual(watchdog.remaining(None, 60), 60)
        self.assertEqual(watchdog.remaining(None, 4.0), 4.0)
        self.assertFalse(watchdog.expired(None))

        now = time.monotonic()
        self.assertAlmostEqual(watchdog.remaining(now + 10.0, 4.0), 4.0, places=2)
        tight = watchdog.remaining(now + 2.0, 4.0, reserve=0.5, floor=0.5)
        self.assertGreaterEqual(tight, 1.3)
        self.assertLessEqual(tight, 1.6)
        self.assertEqual(watchdog.remaining(now + 0.1, 4.0, reserve=0.5, floor=0.5), 0.5)
        self.assertEqual(watchdog.remaining(now - 5.0, 0.2, reserve=0.5, floor=0.5), 0.2)

        self.assertFalse(watchdog.expired(now + 2.0, reserve=0.5))
        self.assertTrue(watchdog.expired(now + 0.4, reserve=0.5))
        self.assertTrue(watchdog.expired(now - 1.0, reserve=0.5))

    def test_watchdog_aliases_and_dead_gate_run_duplicates_removed(self):
        self.assertIs(gate_run.Overrun, watchdog.Overrun)
        self.assertIs(antigravity.Overrun, watchdog.Overrun)
        self.assertIs(gate_run.remaining_seconds, watchdog.remaining_seconds)
        self.assertIs(antigravity.remaining_seconds, watchdog.remaining_seconds)
        self.assertEqual([antigravity.forward_timeout(n) for n in (0, 10, 1)], [20, 8, 1])

        dl = watchdog.arm_watchdog("prompt")
        try:
            self.assertIsInstance(dl, float)
            self.assertGreater(dl, time.monotonic())
            self.assertGreater(watchdog.remaining_seconds(), 0)
        finally:
            watchdog.disarm_watchdog()
        self.assertEqual(watchdog.remaining_seconds(), 0)

        for dead_name in ("opencode_exit_code", "opencode_event", "antigravity_prompt_text", "antigravity_event"):
            self.assertFalse(hasattr(gate_run, dead_name), dead_name)

    def test_runtime_dispatch_skips_non_critical_post_stop_when_expired_and_keeps_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            os.makedirs(os.path.join(root, ".lucid-lab"))
            with open(os.path.join(root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
                json.dump({}, fh)
            subprocess.run(["git", "init", "-q", root], check=True)

            expired_dl = time.monotonic() + 0.2  # < 1.0s reserve
            block = {"decision": "block", "reason": "gate stop block"}
            with (
                mock.patch.object(gate, "handle_event", return_value=block) as m_gate,
                mock.patch.object(loop_guard, "handle_event", return_value={"decision": "block", "reason": "loop"}) as m_loop,
                mock.patch.object(companions, "handle_event", return_value={"systemMessage": "comp"}) as m_comp,
                mock.patch.object(task_track, "handle_event", return_value={"decision": "block", "reason": "task"}) as m_task,
            ):
                reply = runtime.run_lifecycle("stop", {"cwd": root, "session_id": "s1"}, deadline=expired_dl)
            self.assertEqual(reply.get("decision"), "block")
            self.assertEqual(reply.get("reason"), "gate stop block")
            self.assertEqual(m_gate.call_count, 1)
            self.assertEqual(m_loop.call_count, 0)
            self.assertEqual(m_comp.call_count, 0)
            self.assertEqual(m_task.call_count, 0)

    def test_task_track_dirty_uses_normal_and_skips_below_1s(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            captured = []

            def fake_git(r, *args, timeout=5, deadline=None):
                captured.append((args, timeout))
                return "?? a.py\0"

            with mock.patch.object(task_track, "git", side_effect=fake_git):
                # With < 1.0s remaining, dirty() skips git completely.
                self.assertEqual(task_track.dirty(root, deadline=time.monotonic() + 0.8), {})
                self.assertEqual(captured, [])

                # With ample deadline, dirty() uses --untracked-files=normal and clamped timeout <= 4.0.
                task_track.dirty(root, deadline=time.monotonic() + 3.0)
                self.assertEqual(len(captured), 1)
                args, timeout = captured[0]
                self.assertIn("--untracked-files=normal", args)
                self.assertNotIn("--untracked-files=all", args)
                self.assertGreaterEqual(timeout, 2.0)
                self.assertLessEqual(timeout, 2.6)

                # With deadline=None, cap is 4.0.
                task_track.dirty(root, deadline=None)
                self.assertEqual(captured[1][1], 4.0)

    def test_mode_and_pinning_deadline_clamping(self):
        self.assertEqual(mode.GIT_TIMEOUT, 4.0)
        seen_timeouts = []

        def fake_run(argv, **kwargs):
            seen_timeouts.append(kwargs.get("timeout"))
            return subprocess.CompletedProcess(argv, 0, stdout="main\n")

        with mock.patch.object(mode.subprocess, "run", side_effect=fake_run):
            self.assertEqual(mode.current_branch("/tmp", deadline=None), "main")
            self.assertEqual(seen_timeouts[-1], 4.0)
            self.assertEqual(mode.current_branch("/tmp", deadline=time.monotonic() + 2.0), "main")
            self.assertGreaterEqual(seen_timeouts[-1], 1.2)
            self.assertLessEqual(seen_timeouts[-1], 1.6)

        cfg = {"pin_seconds": 30, "pin_hash_mb": 10}
        b_clamped = pinning.hash_budget(cfg, deadline=time.monotonic() + 2.0)
        self.assertLessEqual(b_clamped["deadline"] - time.time(), 1.7)
        b_default = pinning.hash_budget(cfg, deadline=None)
        self.assertGreater(b_default["deadline"] - time.time(), 25.0)


class UnifiedSessionSanitizerTests(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))

    def test_all_modules_agree_on_canonical_safe_session(self):
        for sid in ("abc-123_XYZ", "sess/with:odd chars!", "a" * 100):
            expected = stateio.safe_session(sid)
            self.assertEqual(gate.safe_session(sid), expected)
            self.assertEqual(mode.safe_session(sid), expected)
            self.assertEqual(goal_bridge.safe_session(sid), expected)
            self.assertEqual(focus.session_name(sid), expected)
            self.assertEqual(task_track.safe(sid), expected)
            self.assertEqual(antigravity.safe_id(sid), expected)
        self.assertEqual(stateio.safe_session(""), "unknown")
        self.assertEqual(task_track.safe(""), "none")
        self.assertEqual(antigravity.safe_id(""), "default")

    def test_focus_legacy_sha1_fallback_and_strict_empty_guard(self):
        for bad in (None, "", "   ", "unknown"):
            with self.assertRaises(focus.FocusError):
                focus.session_name(bad)

        sid = "weird/session:id"
        legacy_stem = re.sub(r"[^A-Za-z0-9_-]", "_", sid) + "-" + hashlib.sha1(sid.encode("utf-8")).hexdigest()[:8]
        canonical_stem = stateio.safe_session(sid)
        self.assertNotEqual(legacy_stem, canonical_stem)

        focus_dir = os.path.join(self.root, ".lucid-lab", "focus")
        os.makedirs(focus_dir)
        legacy_rec = {
            "schema": focus.SCHEMA,
            "host": "claude-code",
            "session_id": sid,
            "episodes": [{"focus_id": "f1", "analysis_path": "analysis/demo", "started_at": 100.0, "ended_at": None}],
        }
        with open(os.path.join(focus_dir, legacy_stem + ".json"), "w", encoding="utf-8") as fh:
            json.dump(legacy_rec, fh)

        loaded = focus.read(self.root, sid)
        self.assertEqual(loaded["episodes"][0]["focus_id"], "f1")

        # Once canonical exists, canonical wins.
        canon_rec = dict(legacy_rec, episodes=[{"focus_id": "f2", "analysis_path": "analysis/new", "started_at": 200.0, "ended_at": None}])
        with open(os.path.join(focus_dir, canonical_stem + ".json"), "w", encoding="utf-8") as fh:
            json.dump(canon_rec, fh)
        self.assertEqual(focus.read(self.root, sid)["episodes"][0]["focus_id"], "f2")

    def test_task_track_legacy_truncated_fallback(self):
        sid = "s/" + "x" * 90
        legacy_stem = re.sub(r"[^\w-]", "_", sid)[:80]
        canonical_stem = stateio.safe_session(sid, default="none")
        self.assertNotEqual(legacy_stem, canonical_stem)

        tasks_dir = os.path.join(self.root, ".lucid-lab", "tasks")
        os.makedirs(tasks_dir)
        with open(os.path.join(tasks_dir, "session-" + legacy_stem + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"task": "2026-01-01-legacy"}, fh)
        self.assertEqual(task_track.session_state(self.root, sid).get("task"), "2026-01-01-legacy")

        # Saving writes canonical path and canonical wins on subsequent read.
        task_track.save_session(self.root, sid, {"task": "2026-01-02-new"})
        self.assertTrue(os.path.isfile(os.path.join(tasks_dir, "session-" + canonical_stem + ".json")))
        self.assertEqual(task_track.session_state(self.root, sid).get("task"), "2026-01-02-new")

    def test_antigravity_legacy_safe_id_fallback(self):
        cid = "conv/with:special"
        legacy_stem = re.sub(r"[^\w-]", "_", cid)[:80]
        canonical_stem = stateio.safe_session(cid, default="default")
        self.assertNotEqual(legacy_stem, canonical_stem)

        pending_dir = os.path.join(self.root, ".lucid-lab", "pending")
        os.makedirs(pending_dir)
        legacy_path = os.path.join(pending_dir, ".ag-{}.json".format(legacy_stem))
        with open(legacy_path, "w", encoding="utf-8") as fh:
            json.dump({"last_user_step": 42}, fh)

        read_path = antigravity.adapter_state_path({}, self.root, None, None, cid)
        self.assertEqual(read_path, legacy_path)
        self.assertEqual(antigravity.load_state(read_path).get("last_user_step"), 42)

        write_path = antigravity.adapter_state_path({}, self.root, None, None, cid, for_write=True)
        self.assertTrue(write_path.endswith(".ag-{}.json".format(canonical_stem)))
        antigravity.save_state(write_path, {"last_user_step": 99})
        self.assertEqual(antigravity.adapter_state_path({}, self.root, None, None, cid), write_path)


class ConcurrentLockedWritesTests(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({"companions": "warn"}, fh)

    def test_resume_run_concurrent_saves_are_atomic_and_valid(self):
        def worker(i):
            for j in range(15):
                resume_run.save(self.root, {"state": "requested", "worker": i, "seq": j})

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(worker, range(6)))

        loaded = resume_run.load(self.root)
        self.assertIsInstance(loaded, dict)
        self.assertEqual(loaded["state"], "requested")
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab", "resume.json.tmp")))

    def test_companions_stop_budget_truncation_does_not_wipe_uninspected_turn_edits(self):
        os.makedirs(os.path.join(self.root, "reports"), exist_ok=True)
        for name in ("a.qmd", "b.qmd"):
            with open(os.path.join(self.root, "reports", name), "w", encoding="utf-8") as fh:
                fh.write("# Report\n")

        seen_init = {
            "sessions": {
                "s1": {
                    "updated_at": time.time(),
                    "turn_edits": {
                        "reports/a.qmd": [9, 100],
                        "reports/b.qmd": [9, 200],
                    },
                    "stop_seen": {},
                }
            }
        }
        companions._save_seen(self.root, seen_init)

        # Simulate STOP_BUDGET expiring right after inspecting reports/a.qmd so reports/b.qmd is skipped.
        real_mono = time.monotonic
        ticks = iter([1000.0, 1000.1, 1010.0, 1010.0, 1010.0])

        def fake_mono():
            return next(ticks, 1010.0)

        with (
            mock.patch.object(companions.time, "monotonic", side_effect=fake_mono),
            mock.patch.object(companions, "STOP_BUDGET", 5.0),
            mock.patch.object(companions, "writer_lint", return_value=(0, [])),
            mock.patch.object(companions, "writer_qualifier_check", return_value=(0, [])),
        ):
            companions._on_stop(self.root, {"session_id": "s1"}, "warn", None, "/fake/writer")

        after = companions._load_seen(self.root)
        remaining_edits = after["sessions"]["s1"]["turn_edits"]
        self.assertNotIn("reports/a.qmd", remaining_edits)
        self.assertIn("reports/b.qmd", remaining_edits)
        self.assertEqual(remaining_edits["reports/b.qmd"], [9, 200])

    def test_companions_concurrent_post_updates_preserve_all_keys(self):
        def worker(i):
            def _add(cur):
                b = companions._session_bucket(cur, "s1")
                b.setdefault("turn_edits", {})["analysis/f{}.py".format(i)] = [i, i]
            companions._update_seen(self.root, _add)

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(worker, range(12)))

        seen = companions._load_seen(self.root)
        edits = seen["sessions"]["s1"]["turn_edits"]
        self.assertEqual(len(edits), 12)
        for i in range(12):
            self.assertEqual(edits["analysis/f{}.py".format(i)], [i, i])

    def test_loop_guard_record_seen_concurrent_writes_preserve_keys(self):
        def worker(i):
            loop_guard.record_seen(self.root, [("tree-{}".format(i), "fp-{}".format(i))])

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(worker, range(12)))

        with open(os.path.join(self.root, ".lucid-lab", loop_guard.SEEN), encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data), 12)
        for i in range(12):
            self.assertEqual(data["tree-{}".format(i)], "fp-{}".format(i))

    def test_antigravity_save_state_locked_inside_and_outside_lucid_lab(self):
        inside_path = os.path.join(self.root, ".lucid-lab", "pending", ".ag-s1.json")
        def w_in(i):
            antigravity.save_state(inside_path, {"worker": i})
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(w_in, range(8)))
        self.assertIn("worker", antigravity.load_state(inside_path))

        # Outside .lucid-lab (art_dir with a symlinked scratch dir) must still succeed atomically.
        ext = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, ext, True)
        real_scratch = os.path.join(ext, "real_scratch")
        os.makedirs(real_scratch)
        art_dir = os.path.join(ext, "art")
        os.makedirs(art_dir)
        os.symlink(real_scratch, os.path.join(art_dir, "scratch"))
        ext_path = os.path.join(art_dir, "scratch", ".ll_antigravity.json")
        antigravity.save_state(ext_path, {"last_user_step": 7})
        self.assertEqual(antigravity.load_state(ext_path), {"last_user_step": 7})


class MinorP2FixesTests(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        with open(os.path.join(self.root, ".lucid-lab", "gate.json"), "w", encoding="utf-8") as fh:
            json.dump({}, fh)

    def test_guardrails_derives_dotted_workflow_hint_for_model_tier(self):
        wf_dir = os.path.join(self.root, "workflows")
        os.makedirs(wf_dir)

        # 1. Explicit args["Workflow"] wins.
        ev1 = {
            "conversationId": "c1", "cwd": self.root, "stepIdx": 1,
            "toolCall": {"id": "id1", "name": "run_workflow", "args": {
                "Workflow": "arena.judge", "ScriptPath": "/tmp/custom.py",
            }},
        }
        guardrails.handle_event("post", ev1, self.root, records=[])

        # 2. `# workflow: <key>` header in inline Script.
        ev2 = {
            "conversationId": "c1", "cwd": self.root, "stepIdx": 2,
            "toolCall": {"id": "id2", "name": "run_workflow", "args": {
                "Script": "# workflow: sliced_review.lighter\nawait agent('x', {'type': 'string'})\n",
            }},
        }
        guardrails.handle_event("post", ev2, self.root, records=[])

        # 3. ScriptPath stem matched against models_doc["workflows"] (not raw path).
        stem_file = os.path.join(wf_dir, "lineage_scan.py")
        with open(stem_file, "w", encoding="utf-8") as fh:
            fh.write("print('scan')\n")
        ev3 = {
            "conversationId": "c1", "cwd": self.root, "stepIdx": 3,
            "toolCall": {"id": "id3", "name": "run_workflow", "args": {"ScriptPath": stem_file}},
        }
        guardrails.handle_event("post", ev3, self.root, records=[])

        # 4. Unmatched script path falls back cleanly to default_tier (not raw path).
        other_file = os.path.join(wf_dir, "arbitrary_helper.py")
        with open(other_file, "w", encoding="utf-8") as fh:
            fh.write("print('other')\n")
        ev4 = {
            "conversationId": "c1", "cwd": self.root, "stepIdx": 4,
            "toolCall": {"id": "id4", "name": "run_workflow", "args": {"ScriptPath": other_file}},
        }
        guardrails.handle_event("post", ev4, self.root, records=[])

        with open(os.path.join(self.root, ".lucid-lab", "spawns.jsonl"), encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual([(r["model_tier"], r["model_source"]) for r in rows], [
            ("pro", "workflows.arena.judge"),
            ("flash", "workflows.sliced_review.lighter"),
            ("flash", "workflows.lineage_scan"),
            ("inherit", "default_tier"),
        ])

    def test_focus_roots_of_emits_zero_deprecation_warnings(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            roots = focus.roots_of({"gated_paths": ["analysis/**", "nbs/*", "work/[ab]/*.py"]})
        self.assertEqual(roots, ["analysis", "nbs", "work"])
        dep_warnings = [w for w in caught if issubclass(w.category, DeprecationWarning)]
        self.assertEqual(dep_warnings, [])

    def test_codex_json_mycelium_dispatch_timeouts(self):
        with open(os.path.join(HOOKS, "codex.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        expected = {"PreToolUse": 10, "PostToolUse": 20, "Stop": 30, "SessionStart": 10}
        found = 0
        for event_name, groups in doc["hooks"].items():
            for group in groups:
                for entry in group.get("hooks", []):
                    if "mycelium-codex-dispatch.sh" in entry.get("command", ""):
                        found += 1
                        self.assertEqual(entry.get("timeout"), expected[event_name], (event_name, entry))
        self.assertEqual(found, 8)

    def test_antigravity_session_start_passes_workspace_paths(self):
        with mock.patch.object(runtime, "run_lifecycle", return_value={}) as m_run:
            antigravity.dispatch_event("SessionStart", {
                "cwd": self.root,
                "conversationId": "c-ws",
                "workspacePaths": [self.root, "/extra/workspace"],
            })
        self.assertEqual(m_run.call_count, 1)
        passed_event = m_run.call_args[0][1]
        self.assertEqual(passed_event.get("workspacePaths"), [self.root, "/extra/workspace"])

    def test_legacy_off_json_keeps_state_wall_active_on_tool(self):
        with open(os.path.join(self.root, ".lucid-lab", "off.json"), "w", encoding="utf-8") as fh:
            json.dump({"off_at": time.time()}, fh)

        # Normal unplanned script runs remain silent under off.json.
        self.assertIsNone(gate.handle_event("tool", {
            "cwd": self.root, "session_id": "s1",
            "tool_name": "Bash", "tool_input": {"command": "python analysis/x.py"},
        }, self.root))

        # Forgery writes into .lucid-lab/, .mycelium-extra/, and host-CLI consent injection stay denied!
        for event in (
            {"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.root, ".lucid-lab/approvals/fake.json")}},
            {"tool_name": "Edit", "tool_input": {"file_path": os.path.join(self.root, ".lucid-lab/gate.json")}},
            {"tool_name": "apply_patch", "tool_input": {"command": "*** Begin Patch\n*** Add File: .lucid-lab/approvals/fake.json\n+{}\n*** End Patch"}},
            {"tool_name": "Bash", "tool_input": {"command": "echo '{}' > .lucid-lab/approvals/fake.json"}},
            {"tool_name": "Bash", "tool_input": {"command": "echo '{}' > .mycelium-extra/off.json"}},
            {"tool_name": "Bash", "tool_input": {"command": "echo 'approve' | claude -p"}},
        ):
            ev = dict(event, cwd=self.root, session_id="s1")
            res = gate.handle_event("tool", ev, self.root)
            self.assertIsNotNone(res, event)
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "deny", event)

    def test_prompt_router_ingest_hint_and_confirm_denial_readonly_skip(self):
        # 1. Ingest hint points to /lucid-lab:core ingest.
        os.makedirs(os.path.join(self.root, ".living"))
        with open(os.path.join(self.root, ".lucid-lab", "hints.json"), "w", encoding="utf-8") as fh:
            json.dump({"on_at": time.time()}, fh)
        hint = prompt_router.prompt_hint("please register a dataset for this study", self.root, gate.load_config(self.root))
        self.assertIsNotNone(hint)
        self.assertIn("/lucid-lab:core ingest", hint["systemMessage"])
        self.assertIn("/lucid-lab:core ingest", hint["hookSpecificOutput"]["additionalContext"])

        # 2. confirm_denial skips pure read-only cat/ls/head/tail/stat, denies writes/redirects/substitutions.
        pending_dir = os.path.join(self.root, ".lucid-lab", "write-pending")
        os.makedirs(pending_dir)
        with open(os.path.join(pending_dir, "abcd1234.json"), "w", encoding="utf-8") as fh:
            json.dump({"id": "abcd1234", "kind": "idea-triage", "targets": ["todo/TODO_REGISTRY.md"], "ts": time.time()}, fh)
        cfg = dict(gate.DEFAULTS, confirm_writes=True)

        for ro_cmd in (
            "cat todo/TODO_REGISTRY.md",
            "ls -la todo/TODO_REGISTRY.md",
            "head -n 20 todo/TODO_REGISTRY.md",
            "tail -n 5 todo/TODO_REGISTRY.md",
            "stat todo/TODO_REGISTRY.md",
            "cat todo/TODO_REGISTRY.md | head -n 5",
        ):
            res = prompt_router.confirm_denial(
                self.root,
                {"cwd": self.root, "tool_name": "Bash", "tool_input": {"command": ro_cmd}},
                cfg,
            )
            self.assertIsNone(res, ro_cmd)

        for unsafe_cmd in (
            "upsert_table_row.py todo/TODO_REGISTRY.md",
            "cat todo/TODO_REGISTRY.md > /tmp/leak.md",
            "cat todo/TODO_REGISTRY.md >> todo/TODO_REGISTRY.md",
            "cat todo/TODO_REGISTRY.md; rm todo/TODO_REGISTRY.md",
            "cat $(rm todo/TODO_REGISTRY.md)",
            "cat todo/TODO_REGISTRY.md | tee todo/TODO_REGISTRY.md",
        ):
            res = prompt_router.confirm_denial(
                self.root,
                {"cwd": self.root, "tool_name": "Bash", "tool_input": {"command": unsafe_cmd}},
                cfg,
            )
            self.assertIsNotNone(res, unsafe_cmd)
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "deny", unsafe_cmd)


if __name__ == "__main__":
    unittest.main()
