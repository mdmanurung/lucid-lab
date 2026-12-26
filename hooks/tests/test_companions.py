"""Unit and integration tests for hooks/companions.py and cross-host companion discovery.

Run: /usr/bin/python3.12 hooks/tests/test_companions.py
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
REPORT_SCRIPTS = os.path.join(REPO, "skills", "report", "scripts")

for p in (HOOKS, REPORT_SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)

import antigravity  # noqa: E402
import companions  # noqa: E402
import gate  # noqa: E402
import lucid_coder  # noqa: E402
import lucid_writer  # noqa: E402
import runtime  # noqa: E402


NODE_SHIM = """#!{python}
import json, os, sys
script = sys.argv[1]
cmd = sys.argv[2] if len(sys.argv) > 2 else ""
with open(script, encoding="utf-8") as h:
    src = h.read()
if os.path.basename(script) == "rules.js":
    print(json.dumps([{{"id": "r-0001", "topic": "fig.theme", "lang": "r"}}]))
    sys.exit(0)
if os.path.basename(script) == "contract.js":
    target = sys.argv[3] if len(sys.argv) > 3 else ""
    text = open(target, encoding="utf-8").read() if target and os.path.isfile(target) else ""
    if cmd == "status":
        if "approved: true" in text:
            print("approved")
            sys.exit(0)
        if "stale: true" in text:
            print("approval stale")
            sys.exit(3)
        print("not approved")
        sys.exit(2)
    if cmd == "asks":
        if "ask" in text:
            print("thresholds.fdr")
        sys.exit(0)
    if cmd == "gates":
        print("1. Check FDR")
        sys.exit(0)
sys.exit(0)
""".format(python=sys.executable)

FAKE_LINT_PY = """#!/usr/bin/env python3
import json, sys
strict = "--strict" in sys.argv
path = sys.argv[-1]
text = open(path, encoding="utf-8").read()
issues = []
if "[EVIDENCE NEEDED]" in text:
    issues.append({"severity": "release", "line": 3, "message": "unresolved evidence/citation placeholder", "match": "[EVIDENCE NEEDED]"})
if "Notably" in text:
    issues.append({"severity": "style", "line": 4, "message": "stock emphasis/signposting", "match": "Notably"})
if "--json" in sys.argv:
    print(json.dumps(issues))
sys.exit(1 if (strict and any(x["severity"] == "release" for x in issues)) else 0)
"""

FAKE_QUAL_PY = """#!/usr/bin/env python3
import json, sys
strict_err = False
issues = []
if "--ledger" in sys.argv:
    idx = sys.argv.index("--ledger")
    ledger = sys.argv[idx + 1]
    rev = open(sys.argv[-1], encoding="utf-8").read()
    if "exploratory" in open(ledger, encoding="utf-8").read() and "exploratory" not in rev:
        issues.append({"severity": "error", "line": 0, "message": "ledger qualifier dropped", "match": "exploratory"})
        strict_err = True
if "--json" in sys.argv:
    print(json.dumps(issues))
sys.exit(1 if strict_err else 0)
"""

FAKE_LEDGER_PY = """#!/usr/bin/env python3
import sys
path = sys.argv[-1]
first = open(path, encoding="utf-8").readline().strip()
if "claim_id" not in first:
    print("missing required columns: claim_id", file=sys.stderr)
    sys.exit(1)
print("OK")
sys.exit(0)
"""


def write_file(path, content, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    if executable:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


class CrossHostDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.clean_env = {
            k: v for k, v in os.environ.items()
            if k not in (
                "LL_LUCID_CODER_ROOT", "LUCID_CODER_ROOT",
                "LL_LUCID_WRITER_ROOT", "LUCID_WRITER",
                "CLAUDE_CONFIG_DIR", "CODEX_HOME",
                "ANTIGRAVITY_CONFIG_DIR", "GEMINI_CONFIG_DIR", "OPENCODE_CONFIG_DIR",
                "ANTIGRAVITY_CONVERSATION_ID", "CLAUDE_CODE_SESSION_ID",
            )
        }

    def test_discovers_all_four_hosts_and_preserves_hermeticity(self):
        home = os.path.join(self.tmp, "home")
        agy_coder = os.path.join(home, ".gemini", "config", "plugins", "lucid-coder")
        agy_writer = os.path.join(home, ".gemini", "config", "plugins", "lucid-writer")
        write_file(os.path.join(agy_coder, "scripts", "rules.js"), "//\n")
        write_file(os.path.join(agy_writer, "skills", "lucid-writer", "SKILL.md"), "# W\n")
        write_file(os.path.join(agy_writer, "skills", "lucid-writer", "scripts", "lint.py"), "#\n")

        with mock.patch.dict(os.environ, dict(self.clean_env, HOME=home), clear=True):
            self.assertEqual(lucid_coder.root("antigravity"), agy_coder)
            self.assertEqual(lucid_writer.root("antigravity"), agy_writer)

        # Hermeticity: setting CLAUDE_CONFIG_DIR to an empty dir must NOT leak HOME/.gemini
        empty_claude = os.path.join(self.tmp, "empty_claude")
        os.makedirs(empty_claude)
        with mock.patch.dict(os.environ, dict(self.clean_env, HOME=home, CLAUDE_CONFIG_DIR=empty_claude), clear=True):
            self.assertIsNone(lucid_coder.root())
            self.assertIsNone(lucid_writer.root())

        # Override "" forces None
        with mock.patch.dict(os.environ, dict(self.clean_env, HOME=home, LL_LUCID_CODER_ROOT="", LL_LUCID_WRITER_ROOT=""), clear=True):
            self.assertIsNone(lucid_coder.root())
            self.assertIsNone(lucid_writer.root())

    def test_read_only_checker_accepts_all_hosts_and_rejects_in_repo(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo)
        in_repo = os.path.join(repo, "skills", "lucid-writer", "scripts", "lint.py")
        write_file(in_repo, "#\n")

        home = os.path.join(self.tmp, "home")
        agy_lint = os.path.join(home, ".gemini", "config", "plugins", "lucid-writer", "skills", "lucid-writer", "scripts", "lint.py")
        agy_ledger = os.path.join(home, ".gemini", "config", "plugins", "lucid-writer", "skills", "lucid-writer", "scripts", "validate_ledger.py")
        write_file(os.path.join(home, ".gemini", "config", "plugins", "lucid-writer", "skills", "lucid-writer", "SKILL.md"), "# W\n")
        write_file(agy_lint, "#\n")
        write_file(agy_ledger, "#\n")

        with mock.patch.dict(os.environ, dict(self.clean_env, HOME=home), clear=True):
            self.assertTrue(gate.read_only_checker(repo, repo, agy_lint))
            self.assertTrue(gate.read_only_checker(repo, repo, agy_ledger))
            self.assertFalse(gate.read_only_checker(repo, repo, in_repo))


class CompanionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.root, ".lucid-lab"))
        write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({}))

        self.coder = os.path.join(self.tmp, "coder")
        write_file(os.path.join(self.coder, "scripts", "rules.js"), "// rules\n")
        write_file(os.path.join(self.coder, "scripts", "contract.js"), "// contract\n")

        self.writer = os.path.join(self.tmp, "writer")
        write_file(os.path.join(self.writer, "skills", "lucid-writer", "SKILL.md"), "# W\n")
        write_file(os.path.join(self.writer, "skills", "lucid-writer", "scripts", "lint.py"), FAKE_LINT_PY)
        write_file(os.path.join(self.writer, "skills", "lucid-writer", "scripts", "qualifier_check.py"), FAKE_QUAL_PY)
        write_file(os.path.join(self.writer, "skills", "lucid-writer", "scripts", "validate_ledger.py"), FAKE_LEDGER_PY)

        self.bindir = os.path.join(self.tmp, "bin")
        write_file(os.path.join(self.bindir, "node"), NODE_SHIM, executable=True)

        self.env = {
            "LL_LUCID_CODER_ROOT": self.coder,
            "LL_LUCID_WRITER_ROOT": self.writer,
            "PATH": self.bindir + os.pathsep + os.environ.get("PATH", ""),
        }

    def test_post_tool_routes_plot_code_and_debounces(self):
        plot_file = os.path.join(self.root, "analysis", "pbmc", "code", "02_plot.R")
        write_file(plot_file, "library(ggplot2)\np <- ggplot(df) + geom_point()\n")
        write_file(os.path.join(self.root, "contracts", "pbmc.yaml"), "approved: false\n")

        with mock.patch.dict(os.environ, self.env):
            ev = {
                "cwd": self.root,
                "session_id": "s1",
                "tool_name": "Write",
                "tool_input": {"file_path": "analysis/pbmc/code/02_plot.R"},
            }
            r1 = runtime.run_lifecycle("post", ev, host="claude")
            ctx = r1["hookSpecificOutput"]["additionalContext"]
            self.assertIn("lucid-coder", ctx)
            self.assertIn("figure-style", ctx)
            self.assertIn("r-0001 (fig.theme)", ctx)
            self.assertIn("not approved", ctx)

            # Second identical edit is debounced
            r2 = runtime.run_lifecycle("post", ev, host="claude")
            self.assertNotIn("hookSpecificOutput", r2)

    def test_post_tool_routes_prose_and_ignores_operational_md(self):
        qmd = os.path.join(self.root, "reports", "manuscript.qmd")
        write_file(qmd, "# Title\n\nResult.\n[EVIDENCE NEEDED]\nNotably, it worked.\n")
        write_file(os.path.join(self.root, ".lucid-writer", "voice.md"), "concise\n")
        plan_md = os.path.join(self.root, "analysis", "pbmc", "plans", "PLAN.md")
        write_file(plan_md, "# Plan\n[EVIDENCE NEEDED]\n")

        with mock.patch.dict(os.environ, self.env):
            r_qmd = runtime.run_lifecycle("post", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Edit", "tool_input": {"file_path": "reports/manuscript.qmd"},
            }, host="claude")
            ctx = r_qmd["hookSpecificOutput"]["additionalContext"]
            self.assertIn("lucid-writer", ctx)
            self.assertIn(".lucid-writer/voice.md", ctx)
            self.assertIn("L3: [release]", ctx)

            r_plan = runtime.run_lifecycle("post", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Write", "tool_input": {"file_path": "analysis/pbmc/plans/PLAN.md"},
            }, host="claude")
            self.assertNotIn("lucid-writer", json.dumps(r_plan))

    def test_pre_tool_contract_and_ledger_guards_warn_and_block(self):
        write_file(os.path.join(self.root, "contracts", "pbmc.yaml"), "ask\n")
        write_file(os.path.join(self.root, "analysis", "pbmc", "code", "01_fit.py"), "print(1)\n")

        with mock.patch.dict(os.environ, self.env):
            # warn mode (default)
            r_warn = companions.handle_event("tool", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Bash", "tool_input": {"command": "python analysis/pbmc/code/01_fit.py"},
            }, self.root)
            self.assertIn("not approved", r_warn["systemMessage"])

            # block mode
            write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({"companions": "block"}))
            r_block = companions.handle_event("tool", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Bash", "tool_input": {"command": "python analysis/pbmc/code/01_fit.py"},
            }, self.root)
            self.assertEqual(r_block["hookSpecificOutput"]["permissionDecision"], "deny")

            # malformed claims.csv Write denied in block mode
            r_csv = companions.handle_event("tool", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Write", "tool_input": {"file_path": ".lucid-writer/claims.csv", "content": "bad,col\n1,2\n"},
            }, self.root)
            self.assertEqual(r_csv["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_stop_gate_blocks_once_and_bridges_plan_card(self):
        write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({"companions": "block"}))
        write_file(os.path.join(self.root, "contracts", "pbmc.yaml"), "approved: true\n")
        qmd = os.path.join(self.root, "reports", "manuscript.qmd")
        write_file(qmd, "# Title\n\nResult.\n[EVIDENCE NEEDED]\n")
        write_file(os.path.join(self.root, ".lucid-writer", "claims.csv"),
                   "claim_id,claim,class,evidence,scope,inference_ceiling,status,location,notes,qualifiers\n"
                   "C1,x,OBSERVED,e,s,DESCRIPTIVE,supported,loc,n,exploratory\n")

        with mock.patch.dict(os.environ, self.env):
            # Edit qmd in PostToolUse
            companions.handle_event("post", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Write", "tool_input": {"file_path": "reports/manuscript.qmd"},
            }, self.root)
            # Stop blocks once in block mode
            r1 = companions.handle_event("stop", {
                "cwd": self.root, "session_id": "s1",
                "last_assistant_message": "| 1 | `analysis/pbmc/code/01_fit.py` | x | y |\n\nPlan status: READY\n",
            }, self.root)
            self.assertEqual(r1["decision"], "block")
            self.assertIn("release-tier lint flag", r1["reason"])
            self.assertIn("missing ledger qualifier", r1["reason"])
            self.assertIn("contracts/pbmc.yaml (approved)", r1["systemMessage"])

            # stop_hook_active=True does not re-block
            r2 = companions.handle_event("stop", {
                "cwd": self.root, "session_id": "s1", "stop_hook_active": True,
            }, self.root)
            self.assertNotEqual(r2.get("decision"), "block")

    def test_minimal_preset_and_missing_node_fail_open(self):
        write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({"preset": "minimal"}))
        write_file(os.path.join(self.root, "analysis", "pbmc", "code", "01.py"), "print(1)\n")
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(companions.handle_event("post", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Write", "tool_input": {"file_path": "analysis/pbmc/code/01.py"},
            }, self.root), {})

        # Without node on PATH, standard mode fails open without raising
        write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({}))
        with mock.patch.dict(os.environ, {"LL_LUCID_CODER_ROOT": self.coder, "LL_LUCID_WRITER_ROOT": self.writer, "PATH": "/nonexistent"}):
            res = companions.handle_event("tool", {
                "cwd": self.root, "session_id": "s1",
                "tool_name": "Bash", "tool_input": {"command": "python analysis/pbmc/code/01.py"},
            }, self.root)
            self.assertEqual(res, {})

    def test_antigravity_post_to_pre_invocation_and_stop_continue(self):
        write_file(os.path.join(self.root, ".lucid-lab", "gate.json"), json.dumps({"companions": "block"}))
        qmd = os.path.join(self.root, "reports", "manuscript.qmd")
        write_file(qmd, "# Title\n\nResult.\n[EVIDENCE NEEDED]\n")
        art = os.path.join(self.tmp, "art")
        os.makedirs(os.path.join(art, "scratch"))

        with mock.patch.dict(os.environ, self.env):
            post_reply = antigravity.dispatch_event("PostToolUse", {
                "cwd": self.root,
                "conversationId": "conv-1",
                "artifactDirectoryPath": art,
                "toolCall": {"name": "write_file", "args": {"Path": "reports/manuscript.qmd", "Content": "# Title\n[EVIDENCE NEEDED]\n"}},
            })
            self.assertEqual(post_reply, {})
            pre_reply = antigravity.dispatch_event("PreInvocation", {
                "cwd": self.root,
                "conversationId": "conv-1",
                "artifactDirectoryPath": art,
                "invocationNum": 1,
                "lastUserInput": "check",
            })
            joined = json.dumps(pre_reply)
            self.assertIn("lucid-writer", joined)

            stop_reply = antigravity.dispatch_event("Stop", {
                "cwd": self.root,
                "conversationId": "conv-1",
                "artifactDirectoryPath": art,
                "last_assistant_message": "Done.",
            })
            self.assertEqual(stop_reply.get("decision"), "continue")
            self.assertIn("release-tier lint flag", stop_reply.get("reason", ""))


if __name__ == "__main__":
    unittest.main()
