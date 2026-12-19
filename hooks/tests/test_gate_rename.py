"""The rename's old names (.mycelium-extra/, MYCELIUM_EXTRA_*), strict's fallbacks, `ll verify`, and the narrow
read-only checker allow. Each drives the shipped entry point, hooks/py.sh or hooks/llpy."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.dirname(HERE)
REPO = os.path.dirname(HOOKS)
sys.path.insert(0, HOOKS)
import gate  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = os.path.realpath(self.tmp.name)
        self.repo = self.folder("repo")
        self.home = self.folder("home")
        self.env = dict((k, v) for k, v in os.environ.items() if not k.startswith(("LUCID_LAB", "MYCELIUM", "CLAUDE")))
        self.env.pop("CODEX_HOME", None)
        self.env.update(HOME=self.home, LUCID_LAB_PYTHON=sys.executable, LL_ALL_HOOKS="0")

    def folder(self, *parts):
        path = os.path.join(self.top, *parts)
        os.makedirs(path, exist_ok=True)
        return path

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def config(self, value, state=".lucid-lab"):
        self.write(os.path.join(self.repo, state, "gate.json"), json.dumps(value))

    def hook(self, action, event, env=None, launcher="py.sh"):
        done = subprocess.run(["/bin/sh", os.path.join(HOOKS, launcher), "--hook", os.path.join(HOOKS, "gate_run.py"),
                               action], input=json.dumps(event), capture_output=True, text=True, cwd=self.top,
                              env=env or self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout) if done.stdout.strip() else {}

    def bash(self, command, cwd=None, env=None):
        return self.hook("tool", {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd or self.repo,
                                  "session_id": "s", "tool_use_id": "t"}, env)

    def decision(self, reply):
        return (reply.get("hookSpecificOutput") or {}).get("permissionDecision")


class LegacyStateTest(Base):
    def test_tool_and_prompt_warn_and_allow(self):
        self.config({}, ".mycelium-extra")
        for all_hooks in ("0", "1"):
            env = dict(self.env, LL_ALL_HOOKS=all_hooks)
            reply = self.bash("python3 analysis/a.py", env=env)
            self.assertIsNone(self.decision(reply))
            self.assertIn("gate is OFF", reply["systemMessage"])
            reply = self.hook("prompt", {"prompt": "hello", "cwd": self.repo, "session_id": "s"}, env)
            self.assertIn("gate is OFF", reply["systemMessage"])
            self.assertIn("migrate", reply["hookSpecificOutput"]["additionalContext"])

    def test_on_error_deny_and_strict_deny_the_tool_call(self):
        for config in ({"on_error": "deny"}, {"preset": "strict"}):
            self.config(config, ".mycelium-extra")
            for all_hooks in ("0", "1"):
                reply = self.bash("ls", env=dict(self.env, LL_ALL_HOOKS=all_hooks))
                self.assertEqual(self.decision(reply), "deny", config)

    def test_named_from_outside_the_repository(self):
        self.config({"on_error": "deny"}, ".mycelium-extra")
        reply = self.bash("python3 {}/analysis/a.py".format(self.repo), cwd=self.folder("elsewhere"))
        self.assertEqual(self.decision(reply), "deny")

    def test_a_migrated_repository_says_nothing(self):
        self.config({"on_error": "deny"}, ".mycelium-extra")
        self.config({})
        self.assertEqual(self.bash("ls"), {})

    def test_no_python(self):
        self.config({"on_error": "deny"}, ".mycelium-extra")
        env = dict(self.env, PATH=self.folder("nobin"))
        env.pop("LUCID_LAB_PYTHON")
        event = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": self.repo}
        reply = self.hook("tool", event, env, "llpy")
        self.assertEqual(self.decision(reply), "deny")
        self.assertIn(".mycelium-extra", reply["systemMessage"])
        self.assertEqual(self.hook("post", event, env, "llpy"), {})


class StrictFallbackTest(Base):
    def test_no_python_honours_preset_strict(self):
        env = dict(self.env, PATH=self.folder("nobin"))
        env.pop("LUCID_LAB_PYTHON")
        event = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": self.repo}
        for config, expected in (({"preset": "strict"}, "deny"), ({"preset": "strict", "on_error": "allow"}, None),
                                 ({"preset": "minimal"}, None)):
            self.config(config)
            self.assertEqual(self.decision(self.hook("tool", event, env, "llpy")), expected, config)

    def test_a_gate_that_cannot_load_denies_for_the_repository_the_call_names(self):
        self.config({"on_error": "deny"})
        broken = self.folder("plugin", "hooks")
        for name in os.listdir(HOOKS):
            if name.endswith(".py") or name in ("py.sh", "llpy"):
                shutil.copy(os.path.join(HOOKS, name), broken)
        self.write(os.path.join(broken, "runtime.py"), "raise ImportError('broken')\n")
        event = {"tool_name": "Bash", "tool_input": {"command": "python3 {}/analysis/a.py".format(self.repo)},
                 "cwd": self.folder("elsewhere")}
        done = subprocess.run(["/bin/sh", os.path.join(broken, "py.sh"), "--hook", os.path.join(broken, "gate_run.py"),
                               "tool"], input=json.dumps(event), capture_output=True, text=True, env=self.env)
        self.assertEqual(self.decision(json.loads(done.stdout)), "deny", done.stdout)


class EnvAliasTest(Base):
    def test_old_interpreter_variable(self):
        marker = os.path.join(self.top, "used")
        fake = self.write(os.path.join(self.top, "fakepy"), "#!/bin/sh\n: > '{}'\n".format(marker))
        os.chmod(fake, 0o755)
        env = dict(self.env, MYCELIUM_EXTRA_PYTHON=fake)
        env.pop("LUCID_LAB_PYTHON")
        subprocess.run(["/bin/sh", os.path.join(HOOKS, "llpy"), "x.py"], env=env, check=True)
        self.assertTrue(os.path.exists(marker))

    def test_old_explore_prefix(self):
        for name in ("LUCID_LAB_EXPLORE", "MYCELIUM_EXTRA_EXPLORE"):
            self.write(os.path.join(self.repo, "analysis", "a.py"), "x = 1\n")
            self.config({})
            self.hook("prompt", {"prompt": "allow explore", "cwd": self.repo, "session_id": "s"})
            self.assertIsNone(self.decision(self.bash(name + "=1 python3 analysis/a.py")), name)


class VerifyLauncherTest(Base):
    def test_ll_verify_write_needs_confirmation(self):
        self.config({"confirm_writes": True})
        ll = os.path.join(HOOKS, "ll")
        for command in ("{} verify write 0123abcd --analysis-dir analysis/x".format(ll),
                        "sh '{}' verify write 0123abcd".format(ll), "hooks/ll verify write 0123abcd"):
            reply = self.bash(command)
            self.assertEqual(self.decision(reply), "deny", command)
            self.assertIn("confirm", reply["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.decision(self.bash(ll + " verify report")))

    def test_the_launcher_is_not_a_run_in_an_unknown_folder(self):
        self.config({})
        self.assertIsNone(self.decision(self.bash('cd "$D" && hooks/ll where')))


class LauncherOperandTest(Base):
    def setUp(self):
        super().setUp()
        self.config({})
        self.write(os.path.join(self.repo, "analysis", "a.py"), "x = 1\n")

    def test_a_file_named_ll_does_not_hide_its_operands(self):
        for path in ("hooks/ll", "tools/hooks/ll", os.path.join(self.top, "zz", "hooks", "ll")):
            for command in ("bash {} analysis/a.py".format(path), "sh {} verify < analysis/a.py".format(path),
                            "{} analysis/a.py".format(path if os.sep in path[:1] else "./" + path)):
                self.assertEqual(self.decision(self.bash(command)), "deny", command)

    def test_the_plugin_launcher_still_runs_its_subcommands(self):
        self.write(os.path.join(self.repo, "analysis", "x", "reports", "r.qmd"), "---\ntitle: r\n---\n")
        ll = os.path.join(HOOKS, "ll")
        for command in (ll + " verify report analysis/x", "sh " + ll + " verify report analysis/x",
                        "cd analysis && " + ll + " where",
                        ll + " verify report abc --claims analysis/x/reports/r.qmd",
                        "sh " + ll + " verify reproduce --analysis-dir analysis/x --claims analysis/x/reports/r.qmd"):
            self.assertIsNone(self.decision(self.bash(command)), command)


class LauncherExecOptionTest(Base):
    def setUp(self):
        super().setUp()
        self.config({})
        for name in ("run.sh", "tool", "a.tsv"):
            self.write(os.path.join(self.repo, "analysis", name), "x\n")

    def test_an_operand_the_subcommand_executes_is_a_run(self):
        ll = os.path.join(HOOKS, "ll")
        ideas = " ideas --root . --plugin-root " + REPO + " --text-file t.txt "
        for launcher in (ll, "sh " + ll):
            for command in (launcher + ideas + "--helper analysis/run.sh --python sh",
                            launcher + ideas + "--helper=analysis/run.sh --python=sh",
                            launcher + " init --tools --rscript analysis/run.sh",
                            launcher + " init --tools --rscript=analysis/tool",
                            launcher + " init --tools --scil analysis/tool",
                            launcher + " init --tools --rscript \"$PWD/analysis/tool\"",
                            launcher + " init --tools --rscript \"$R\"",
                            launcher + " verify report abc --sacct analysis/tool",
                            "cd analysis && " + launcher + " ideas --helper run.sh --python sh --text-file t"):
                self.assertEqual(self.decision(self.bash(command)), "deny", command)

    def test_executables_outside_the_gated_paths_and_data_operands_pass(self):
        ll = os.path.join(HOOKS, "ll")
        for command in (ll + " init --tools --rscript /usr/bin/Rscript --scilintr scilintr",
                        ll + " ideas --plugin-root \"$CLAUDE_PLUGIN_ROOT\" --helper /x/upsert.py --text-file t",
                        "cd analysis && " + ll + " ideas --python python3 --text-file t",
                        'cd "$D" && ' + ll + " init --tools --rscript Rscript",
                        ll + " diagnose analysis/a.tsv analysis/a.tsv"):
            self.assertIsNone(self.decision(self.bash(command)), command)


class LauncherAnyOperandTest(Base):
    def setUp(self):
        super().setUp()
        self.config({})
        for name in ("run.sh", "tool", "a.tsv", "r.qmd"):
            self.write(os.path.join(self.repo, "analysis", name), "x\n")

    def test_any_operand_or_option_value_naming_a_gated_file_is_a_run(self):
        ll = os.path.join(HOOKS, "ll")
        for launcher in (ll, "sh " + ll, "sh -e " + ll, "llpy " + os.path.join(HOOKS, "cli.py")):
            launcher = launcher.replace("llpy ", os.path.join(HOOKS, "llpy") + " ")
            for tail in (" diagnose analysis/run.sh", " where --new-option analysis/tool",
                         " where --new-option=analysis/tool"):
                self.assertEqual(self.decision(self.bash(launcher + tail)), "deny", launcher + tail)

    def test_an_inline_variable_the_call_executes_is_a_run(self):
        ll = os.path.join(HOOKS, "ll")
        for name in ("LL_RSCRIPT", "LL_SCILINTR", "LUCID_LAB_PYTHON", "MYCELIUM_EXTRA_PYTHON", "CLAUDE_PLUGIN_ROOT",
                     "LL_LUCID_CODER_ROOT"):
            for command in (name + "=analysis/tool " + ll + " init --tools",
                            "env " + name + "=analysis/tool sh " + ll + " init --tools"):
                self.assertEqual(self.decision(self.bash(command)), "deny", command)

    def test_documents_tables_folders_redirects_and_other_variables_pass(self):
        ll = os.path.join(HOOKS, "ll")
        os.makedirs(os.path.join(self.repo, "analysis", "x"))
        for command in (ll + " diagnose analysis/a.tsv analysis/a.tsv", ll + " verify report analysis/x",
                        ll + " verify report abc --claims analysis/r.qmd", ll + " where > analysis/tool",
                        "OUT=analysis/tool LL_RSCRIPT=/usr/bin/Rscript " + ll + " init --tools"):
            self.assertIsNone(self.decision(self.bash(command)), command)


class CheckerTest(Base):
    def setUp(self):
        super().setUp()
        self.config({})
        self.write(os.path.join(self.repo, "analysis", "x", "reports", "r.qmd"), "---\ntitle: r\n---\n")
        self.write(os.path.join(self.repo, "analysis", "a.py"), "x = 1\n")
        self.qmd = "analysis/x/reports/r.qmd"
        base = os.path.join(self.home, ".claude", "plugins", "cache", "lucid-writer", "lucid-writer", "1.0.0",
                            "skills", "lucid-writer", "scripts")
        self.lint = self.write(os.path.join(base, "lint.py"), "")
        self.check = self.write(os.path.join(base, "qualifier_check.py"), "")
        self.other = self.write(os.path.join(base, "other.py"), "")
        self.stray = self.write(os.path.join(self.top, "tmp", "scripts", "lint.py"), "")

    def test_installed_checkers_read_a_report(self):
        for command in ("python3 {} {}".format(self.lint, self.qmd),
                        "python3 -I {} --strict {}".format(self.lint, self.qmd),
                        "python3 {} {} {}".format(self.check, self.qmd, self.qmd),
                        "python3 {} < {}".format(self.lint, self.qmd)):
            self.assertIsNone(self.decision(self.bash(command)), command)

    def test_nothing_else_is_widened(self):
        for command in ("python3 {} {}".format(self.other, self.qmd),
                        "python3 {} {}".format(self.stray, self.qmd),
                        "PYTHONPATH=analysis python3 {} {}".format(self.lint, self.qmd),
                        "python3 {} <(python3 analysis/a.py)".format(self.lint),
                        "python3 {} $(python3 analysis/a.py)".format(self.lint),
                        "python3 {} {}; python3 analysis/a.py".format(self.lint, self.qmd),
                        "python3 {} analysis/a.py".format(self.lint),
                        "python3 {} {} analysis/a.py".format(self.check, self.qmd),
                        "python3 {} < analysis/a.py".format(self.lint),
                        "python3 analysis/a.py {}".format(self.lint),
                        "quarto render " + self.qmd):
            self.assertEqual(self.decision(self.bash(command)), "deny", command)


if __name__ == "__main__":
    unittest.main()
