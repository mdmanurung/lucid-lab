"""Unit tests for hooks/guardrails.py (PreToolUse guardrails and PostToolUse spawns.jsonl)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HOOKS not in sys.path:
    sys.path.insert(0, HOOKS)
sys.dont_write_bytecode = True

import gate  # noqa: E402
import guardrails  # noqa: E402


class GuardrailsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".lucid-lab"), exist_ok=True)
        os.makedirs(os.path.join(self.root, "data", "raw"), exist_ok=True)
        self.write(".lucid-lab/gate.json", json.dumps({"pin_scripts": True}))
        self.write("data/raw/counts.csv", "a,b\n1,2\n")
        self.cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    def write(self, rel, content):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        return path

    def tool_event(self, name, args, step_idx=1, cid=None):
        return {
            "conversationId": cid or self.cid,
            "cwd": self.root,
            "stepIdx": step_idx,
            "toolCall": {"id": "call-{}".format(step_idx), "name": name, "args": args},
        }

    def spawns(self):
        path = os.path.join(self.root, ".lucid-lab", "spawns.jsonl")
        if not os.path.isfile(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def init_git(self, path=None):
        target = path or self.root
        env = dict(
            os.environ,
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@e",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@e",
        )
        subprocess.run(["git", "init", "-q", target], check=True, env=env)
        subprocess.run(["git", "-C", target, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", target, "commit", "-q", "-m", "init"], check=True, env=env)
        return env

    def test_merge_decisions_precedence_and_no_overwrite_on_deny(self):
        r1 = guardrails.merge_decisions({"decision": "allow", "overwrite": {"model": "m"}}, {"decision": "force_ask", "reason": "r"})
        self.assertEqual(r1["decision"], "force_ask")
        r2 = guardrails.merge_decisions({"decision": "force_ask", "reason": "a"}, {"decision": "deny", "reason": "b", "overwrite": {"x": 1}})
        self.assertEqual(r2, {"decision": "deny", "reason": "b"})
        r3 = guardrails.merge_decisions({"decision": "ask", "reason": "a"}, {"decision": "allow"})
        self.assertEqual(r3["decision"], "ask")

    def test_swarm_add_share_branch_denied_without_plan_allowed_with_plan(self):
        for ws in ("share", "branch"):
            out = guardrails.handle_event(
                "tool",
                self.tool_event("swarm", {"action": "add", "name": "w1", "workspace": ws}),
                self.root,
            )
            self.assertEqual(out["decision"], "deny", ws)
            self.assertIn(ws, out["reason"])

        inherit_out = guardrails.handle_event(
            "tool",
            self.tool_event("swarm", {"action": "add", "name": "reader", "workspace": "inherit"}),
            self.root,
        )
        self.assertEqual(inherit_out["decision"], "allow")

        with mock.patch.object(gate, "active_approvals", return_value=[{"plan_hash": "abcd1234"}]):
            ok_out = guardrails.handle_event(
                "tool",
                self.tool_event("swarm", {"action": "add", "name": "w1", "workspace": "share"}),
                self.root,
            )
            self.assertEqual(ok_out["decision"], "allow")

        with mock.patch.object(gate, "active_approvals", return_value=None):
            timeout_out = guardrails.handle_event(
                "tool",
                self.tool_event("swarm", {"action": "add", "name": "w1", "workspace": "share"}),
                self.root,
            )
            self.assertEqual(timeout_out["decision"], "deny")

    def test_run_workflow_ast_scan(self):
        inline_share = 'await agent("hi", {"type": "string"}, workspace="share")'
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": inline_share}), self.root)["decision"],
            "deny",
        )
        inline_inherit = 'await agent("hi", {"type": "string"}, workspace="inherit")'
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": inline_inherit}), self.root)["decision"],
            "allow",
        )
        indirected = 'ws = args.get("ws", "inherit")\nawait agent("hi", {"type": "string"}, workspace=ws)'
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": indirected, "Args": {"ws": "branch"}}), self.root)["decision"],
            "deny",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": indirected, "Args": {"ws": "inherit"}}), self.root)["decision"],
            "allow",
        )
        wf_path = self.write("wf.py", inline_share)
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "ScriptPath": wf_path}), self.root)["decision"],
            "deny",
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "ScriptPath": "missing.py"}), self.root)["decision"],
            "deny",
        )
        dynamic = 'await agent("hi", {"type": "string"}, workspace=compute_ws())'
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": dynamic}), self.root)["decision"],
            "deny",
        )

    def test_invoke_subagent_defensive_check(self):
        out = guardrails.handle_event(
            "tool",
            self.tool_event("invoke_subagent", {"TypeName": "self", "Role": "r", "Prompt": "p", "workspace": "branch"}),
            self.root,
        )
        self.assertEqual(out["decision"], "deny")
        ok = guardrails.handle_event(
            "tool",
            self.tool_event("invoke_subagent", {"TypeName": "self", "Role": "r", "Prompt": "p"}),
            self.root,
        )
        self.assertEqual(ok["decision"], "allow")

    def test_destructive_git_p0_and_p1_rules(self):
        for cmd in (
            "git reset --hard",
            "git reset --hard HEAD~1",
            "git push --force origin main",
            "git push -f origin feat",
            "git push -uf origin feat",
            "git push origin +main",
            "git clean -fd",
            "git checkout -- .",
            "git restore .",
            "git branch -D feature",
            "git push --force-with-lease origin main",
            "sh -c 'git reset --hard'",
        ):
            out = guardrails.handle_event("tool", self.tool_event("run_command", {"CommandLine": cmd}), self.root)
            self.assertEqual(out["decision"], "force_ask", cmd)

        for cmd in ("git push --force-with-lease origin feat", "git stash drop", "git stash clear"):
            out = guardrails.handle_event("tool", self.tool_event("run_command", {"CommandLine": cmd}), self.root)
            self.assertEqual(out["decision"], "ask", cmd)

        for safe_cmd in ("git push --dry-run --force origin feat", "git clean -n", "git status", "git reset --soft HEAD~1", "git push origin feat"):
            out = guardrails.handle_event("tool", self.tool_event("run_command", {"CommandLine": safe_cmd}), self.root)
            self.assertEqual(out["decision"], "allow", safe_cmd)

    def test_data_write_guardrails(self):
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("write_file", {"Path": os.path.join(self.root, "data/raw/counts.csv"), "Content": "x"}), self.root)["decision"],
            "force_ask",
        )
        patch = "*** Update File: data/raw/counts.csv\n@@\n-1,2\n+3,4\n"
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("apply_patch", {"patch": patch}), self.root)["decision"],
            "force_ask",
        )
        for cmd in (
            "echo x > data/raw/counts.csv",
            "rm data/raw/counts.csv",
            "cp /tmp/x data/processed.csv",
            "sed -i 's/1/2/' data/raw/counts.csv",
            "git checkout -- data/raw/counts.csv",
        ):
            out = guardrails.handle_event("tool", self.tool_event("run_command", {"CommandLine": cmd}), self.root)
            self.assertEqual(out["decision"], "force_ask", cmd)

        for safe in ("cat data/raw/counts.csv", "ls -la data/raw", "grep 1 data/raw/counts.csv", "cp data/raw/counts.csv /tmp/copy.csv"):
            out = guardrails.handle_event("tool", self.tool_event("run_command", {"CommandLine": safe}), self.root)
            self.assertEqual(out["decision"], "allow", safe)

    def test_schedule_guardrails(self):
        deny = guardrails.handle_event(
            "tool",
            self.tool_event("schedule", {"DurationSeconds": 60, "Prompt": "approve\n"}),
            self.root,
        )
        self.assertEqual(deny["decision"], "deny")
        daemon = guardrails.handle_event(
            "tool",
            self.tool_event("schedule", {"CronExpression": "*/5 * * * *", "IsDaemon": True, "Prompt": "poll"}),
            self.root,
        )
        self.assertEqual(daemon["decision"], "force_ask")
        unbounded = guardrails.handle_event(
            "tool",
            self.tool_event("schedule", {"CronExpression": "*/5 * * * *", "Prompt": "poll"}),
            self.root,
        )
        self.assertEqual(unbounded["decision"], "force_ask")
        bounded = guardrails.handle_event(
            "tool",
            self.tool_event("schedule", {"CronExpression": "*/5 * * * *", "MaxIterations": 5, "Prompt": "poll"}),
            self.root,
        )
        self.assertEqual(bounded["decision"], "allow")
        oneshot = guardrails.handle_event(
            "tool",
            self.tool_event("schedule", {"DurationSeconds": 120, "Prompt": "check squeue"}),
            self.root,
        )
        self.assertEqual(oneshot["decision"], "allow")

    def test_post_tool_use_spawns_jsonl_and_swarm_kill_checks(self):
        child_id = "11111111-2222-3333-4444-555555555555"
        env = self.init_git()
        wt_parent = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, wt_parent, True)
        wt = os.path.join(wt_parent, "wt")
        subprocess.run(["git", "-C", self.root, "worktree", "add", "-q", "-b", "exp/editor", wt], check=True, env=env)

        # Record inherit worker add + clean kill -> allow.
        rec_inherit = [{"step_index": 10, "status": "DONE", "content": "spawned " + child_id}]
        guardrails.handle_event(
            "post",
            self.tool_event("swarm", {"action": "add", "name": "reader", "workspace": "inherit"}, step_idx=10),
            self.root,
            records=rec_inherit,
        )
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "reader"}), self.root)["decision"],
            "allow",
        )
        rows = self.spawns()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schema"], "lucid-lab.spawn.v1")
        self.assertEqual(rows[0]["schema_version"], 1)
        self.assertEqual(rows[0]["child_conversation_ids"], [child_id])

        # Record dirty share worker -> force_ask on kill.
        child2 = "22222222-3333-4444-5555-666666666666"
        with open(os.path.join(wt, "dirty.txt"), "w", encoding="utf-8") as handle:
            handle.write("uncommitted\n")
        rec_share = [{"step_index": 11, "status": "DONE", "content": "id={} workspace_path={}".format(child2, wt)}]
        guardrails.handle_event(
            "post",
            self.tool_event("swarm", {"action": "add", "name": "editor", "workspace": "share"}, step_idx=11),
            self.root,
            records=rec_share,
        )
        kill_dirty = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "editor"}), self.root)
        self.assertEqual(kill_dirty["decision"], "force_ask")
        self.assertIn("uncommitted", kill_dirty["reason"])

        # Commit on wt -> ahead commit triggers force_ask; unknown worker also triggers force_ask.
        subprocess.run(["git", "-C", wt, "add", "."], check=True, env=env)
        subprocess.run(["git", "-C", wt, "commit", "-q", "-m", "work"], check=True, env=env)
        kill_ahead = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "editor"}), self.root)
        self.assertEqual(kill_ahead["decision"], "force_ask")
        self.assertIn("commit", kill_ahead["reason"])
        kill_unknown = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "ghost"}), self.root)
        self.assertEqual(kill_unknown["decision"], "force_ask")

        # Inherit worker writes directly into gate_root; killing it NEVER blocks on parent receipts!
        receipt_path = os.path.join(self.root, ".lucid-lab", "receipts.jsonl")
        with open(receipt_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"schema": "lucid-lab.receipt.v1", "session_id": child_id, "ts": time.time()}) + "\n")
        kill_inherit_receipt = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "reader"}), self.root)
        self.assertEqual(kill_inherit_receipt["decision"], "allow")

        # Merging exp/editor into gate_root HEAD lands the commit -> kill is now allowed!
        subprocess.run(["git", "-C", self.root, "merge", "-q", "exp/editor", "-m", "merge editor"], check=True, env=env)
        kill_merged = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "editor"}), self.root)
        self.assertEqual(kill_merged["decision"], "allow")

        # Unlanded ephemeral receipt in <wt>/.lucid-lab/receipts.jsonl triggers force_ask until copied to gate_root!
        ephemeral_rec = {"schema": "lucid-lab.receipt.v1", "attempt_id": "att-wt-1", "session_id": child2, "ts": time.time()}
        wt_receipt_path = os.path.join(wt, ".lucid-lab", "receipts.jsonl")
        os.makedirs(os.path.dirname(wt_receipt_path), exist_ok=True)
        with open(wt_receipt_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(ephemeral_rec) + "\n")
        kill_wt_rec = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "editor"}), self.root)
        self.assertEqual(kill_wt_rec["decision"], "force_ask")
        self.assertIn("receipt", kill_wt_rec["reason"])

        with open(receipt_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(ephemeral_rec) + "\n")
        kill_landed_rec = guardrails.handle_event("tool", self.tool_event("swarm", {"action": "kill", "name": "editor"}), self.root)
        self.assertEqual(kill_landed_rec["decision"], "allow")

    def test_hardened_data_writes_exported_helper_and_bypass_probes(self):
        raw_dir = os.path.join(self.root, "data", "raw")
        proc_dir = os.path.join(self.root, "data", "processed")
        os.makedirs(proc_dir, exist_ok=True)

        # 1. Cwd inside data/raw/ with command not mentioning "data" (defeats old `"data" not in cmd` shortcut!).
        hit_cwd = guardrails.check_data_writes("Bash", {"command": "rm -f counts.csv"}, raw_dir, self.root, raw_only=True)
        self.assertIsNotNone(hit_cwd)
        self.assertEqual(hit_cwd[0], "force_ask")
        self.assertIsNotNone(
            guardrails.check_data_writes("run_command", {"CommandLine": "rm -f counts.csv", "Cwd": raw_dir}, self.root, self.root, raw_only=True)
        )
        # Safe read inside data/raw/ remains allowed.
        self.assertIsNone(guardrails.check_data_writes("Bash", {"command": "cat counts.csv"}, raw_dir, self.root, raw_only=True))

        # 2. apply_patch across all 5 payload keys.
        patch_body = "*** Update File: data/raw/counts.csv\n@@\n-1,2\n+3,4\n"
        for key in ("command", "patchText", "patch", "Patch", "content"):
            hit = guardrails.check_data_writes("apply_patch", {key: patch_body}, self.root, self.root, raw_only=True)
            self.assertIsNotNone(hit, key)
            self.assertEqual(hit[0], "force_ask")

        # 3. Segment-aware redirections, Word.subs, cd -P / pushd / env -C, and all hardened shell writers.
        for cmd in (
            "cd data/raw && echo x > counts.csv",
            "cd -P data/raw && rm counts.csv",
            "pushd data/raw && echo x >> counts.csv",
            "env -C data/raw rm counts.csv",
            "env --chdir=data/raw rm counts.csv",
            "echo x >| data/raw/counts.csv",
            "echo x &> data/raw/counts.csv",
            "echo $(rm -rf data/raw/counts.csv)",
            "echo $(echo x > data/raw/counts.csv)",
            "cat <<EOF\n$(rm -f data/raw/counts.csv)\nEOF",
            "dd if=/dev/zero of=data/raw/counts.csv bs=1 count=1",
            "cp -t data/raw /tmp/evil.csv",
            "cp -tdata/raw /tmp/evil.csv",
            "cp --target-directory=data/raw /tmp/evil.csv",
            "mv -t data/raw /tmp/evil.csv",
            "ln -s -t data/raw /tmp/evil.csv",
            "install -t data/raw /tmp/evil.csv",
            "rsync -av /tmp/evil.csv data/raw/ --exclude '*.tmp'",
            "find data/raw -delete",
            "find data/raw -type f -exec rm -f {} \\;",
            "find data/raw -exec sh -c 'rm \"$1\"' _ {} \\;",
            "tar -xf /tmp/a.tar.gz -C data/raw",
            "tar xzf /tmp/a.tar.gz -Cdata/raw",
            "tar -czf data/raw/out.tar.gz analysis/",
            "unzip /tmp/a.zip -d data/raw",
            "python3 -c \"open('data/raw/counts.csv','w').write('x')\"",
            "cd data/raw && python3 -c \"open('counts.csv','w').write('x')\"",
            "Rscript -e 'unlink(\"data/raw/counts.csv\")'",
            "R --slave -e 'write.csv(mtcars, \"data/raw/counts.csv\")'",
            "perl -e 'unlink \"data/raw/counts.csv\"'",
            "perl -pi -e 's/1/2/' data/raw/counts.csv",
            "node -e \"require('fs').writeFileSync('data/raw/counts.csv','x')\"",
            "ruby -e 'File.write(\"data/raw/counts.csv\",\"x\")'",
            "rm -rf data",
        ):
            hit = guardrails.check_data_writes("Bash", {"command": cmd}, self.root, self.root, raw_only=True)
            self.assertIsNotNone(hit, cmd)
            self.assertEqual(hit[0], "force_ask", cmd)

        # 4. Safe read-only commands and non-raw writes under raw_only=True remain allowed.
        for safe_cmd in (
            "grep '>' data/raw/counts.csv",
            "cat <<'EOF'\n$(rm -f data/raw/counts.csv)\nEOF",
            "dd if=data/raw/counts.csv of=/tmp/copy.csv",
            "rsync -t data/raw/counts.csv /tmp/",
            "find data/raw -exec cat {} \\;",
            "tar -tf /tmp/a.tar.gz -C data/raw",
            "tar -czf /tmp/backup.tar.gz data/raw/",
            "unzip -l data/raw/a.zip",
            "python3 -c \"print(open('data/raw/counts.csv').read())\"",
            "Rscript -e 'cat(nrow(read.csv(\"data/raw/counts.csv\")))'",
            "echo x > data/processed/norm.csv",
            "cp /tmp/x data/processed/norm.csv",
        ):
            self.assertIsNone(
                guardrails.check_data_writes("Bash", {"command": safe_cmd}, self.root, self.root, raw_only=True),
                safe_cmd,
            )

    def test_hardened_destructive_git_exported_helper_explore_fuse_and_mindful(self):
        env = self.init_git()
        subprocess.run(["git", "-C", self.root, "checkout", "-q", "-B", "main"], check=True, env=env)

        # Mindful mode: +ref as first positional, --repo, -o, Word.subs, checkout . without --.
        for cmd in (
            "git push +HEAD:main",
            "git push --repo=origin +main",
            "git push --repo origin +main",
            "git push -o ci.skip +HEAD:main",
            "git push --force-with-lease origin main",
            "git push --force-with-lease=main:abc origin",
            "git checkout .",
            "git checkout HEAD .",
            "echo $(git reset --hard)",
            "echo $(git push +HEAD:main)",
            "git -C{} reset --hard".format(self.root),
        ):
            hit = guardrails.check_destructive_git(cmd, self.root, self.root, explore_fuse=False)
            self.assertIsNotNone(hit, cmd)
            self.assertEqual(hit[0], "force_ask", cmd)

        # Explore fuse: allow force-push / +ref / --force-with-lease ONLY when EVERY target is exp/* or detour/*.
        for allowed_exp in (
            "git push --force origin exp/test",
            "git push -f origin detour/try",
            "git push origin +HEAD:exp/test",
            "git push --repo=origin +exp/test",
            "git push --force-with-lease origin exp/test",
            "git push origin main",
        ):
            self.assertIsNone(
                guardrails.check_destructive_git(allowed_exp, self.root, self.root, explore_fuse=True),
                allowed_exp,
            )

        for blocked_exp in (
            "git push +HEAD:main",
            "git push --repo=origin +main",
            "git push --force origin exp/test main",
            "git push --force --all",
            "git push --force --mirror",
            "git push --force",  # current branch is main
            "git push --force-with-lease origin main",
            "git push --force-with-lease origin feat",
            "git push --force-with-lease=main:abc origin exp/test",
            "echo $(git reset --hard)",
        ):
            hit = guardrails.check_destructive_git(blocked_exp, self.root, self.root, explore_fuse=True)
            self.assertIsNotNone(hit, blocked_exp)
            self.assertEqual(hit[0], "force_ask", blocked_exp)

        # On exp/test branch, bare `git push --force` and `git reset --hard` are allowed in explore fuse!
        subprocess.run(["git", "-C", self.root, "checkout", "-q", "-b", "exp/test"], check=True, env=env)
        self.assertIsNone(guardrails.check_destructive_git("git push --force", self.root, self.root, explore_fuse=True))
        self.assertIsNone(guardrails.check_destructive_git("git reset --hard HEAD", self.root, self.root, explore_fuse=True))
        # Still blocked if explicitly targeting main or --all!
        self.assertIsNotNone(guardrails.check_destructive_git("git push --force origin main", self.root, self.root, explore_fuse=True))
        self.assertIsNotNone(guardrails.check_destructive_git("git push --force --all", self.root, self.root, explore_fuse=True))

    def test_scan_workflow_agents_aliases_kwargs_and_compat_wrapper(self):
        aliased = 'f = agent\nawait f("edit", {"type": "string"}, workspace="share")'
        agents, editing, unresolved, err = guardrails.scan_workflow_agents({"Script": aliased}, self.root)
        self.assertIsNone(err)
        self.assertEqual(editing, ["share"])
        self.assertEqual(unresolved, 0)
        self.assertEqual(len(agents), 1)
        self.assertEqual(agents[0]["workspace"], "share")
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": aliased}), self.root)["decision"],
            "deny",
        )

        imported = 'from wf import agent as run_ag\nawait run_ag("judge", {"type": "string"}, role="verifier", workspace="branch", model="gemini-2.5-pro")'
        agents2, editing2, unresolved2, err2 = guardrails.scan_workflow_agents({"Script": imported}, self.root)
        self.assertIsNone(err2)
        self.assertEqual(editing2, ["branch"])
        self.assertEqual(unresolved2, 0)
        self.assertEqual(agents2[0]["role"], "verifier")
        self.assertEqual(agents2[0]["model"], "gemini-2.5-pro")

        kwargs_script = 'await agent("judge", **opts)'
        agents3, editing3, unresolved3, err3 = guardrails.scan_workflow_agents({"Script": kwargs_script}, self.root)
        self.assertIsNone(err3)
        self.assertEqual(editing3, [])
        self.assertEqual(unresolved3, 1)
        self.assertTrue(agents3[0]["has_kwargs"])
        self.assertFalse(agents3[0]["model_resolved"])
        self.assertEqual(
            guardrails.handle_event("tool", self.tool_event("run_workflow", {"Description": "d", "Script": kwargs_script}), self.root)["decision"],
            "deny",
        )
        # Backward-compat alias still returns 3-tuple.
        self.assertEqual(guardrails.scan_workflow_workspaces({"Script": aliased}, self.root), (["share"], 0, None))

    def test_auto_route_swarm_overwrite_opt_in_only(self):
        self.write(".lucid-lab/models.json", json.dumps({
            "auto_route_swarm": False,
            "tiers": {"flash": {"swarm_model": "gemini-flash-pin"}},
            "roles": {"reader": "flash"},
        }))
        off = guardrails.handle_event(
            "tool",
            self.tool_event("swarm", {"action": "add", "name": "reader", "workspace": "inherit"}),
            self.root,
        )
        self.assertNotIn("overwrite", off)

        self.write(".lucid-lab/models.json", json.dumps({
            "auto_route_swarm": True,
            "tiers": {"flash": {"swarm_model": "gemini-flash-pin"}},
            "roles": {"reader": "flash"},
        }))
        on = guardrails.handle_event(
            "tool",
            self.tool_event("swarm", {"action": "add", "name": "reader", "workspace": "inherit"}),
            self.root,
        )
        self.assertEqual(on.get("overwrite"), {"model": "gemini-flash-pin"})

        explicit = guardrails.handle_event(
            "tool",
            self.tool_event("swarm", {"action": "add", "name": "reader", "workspace": "inherit", "model": "custom"}),
            self.root,
        )
        self.assertNotIn("overwrite", explicit)


if __name__ == "__main__":
    unittest.main()
