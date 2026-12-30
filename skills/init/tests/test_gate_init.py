"""Run: python3 skills/init/tests/test_gate_init.py"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "gate_init.py")
PLUGIN = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
GATE = os.path.join(PLUGIN, "hooks", "gate.py")


def run(root, *args):
    with open(SCRIPT) as source:
        return subprocess.check_output([sys.executable, "-", "--root", root] + list(args),
                                       stdin=source, universal_newlines=True)


def read(path):
    with open(path) as handle:
        return handle.read()


class GateInitTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.gate_json = os.path.join(self.root, ".lucid-lab", "gate.json")
        self.ignore = os.path.join(self.root, ".gitignore")

    def tearDown(self):
        shutil.rmtree(self.root)

    def mycelium(self, version):
        """A Mycelium plugin root of `version` (None: no manifest) that the repository's `.mycelium/plugin-root` names."""
        plugin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, plugin)
        if version:
            os.mkdir(os.path.join(plugin, ".claude-plugin"))
            with open(os.path.join(plugin, ".claude-plugin", "plugin.json"), "w") as handle:
                json.dump({"name": "mycelium", "version": version}, handle)
        os.mkdir(os.path.join(self.root, ".mycelium"))
        with open(os.path.join(self.root, ".mycelium", "plugin-root"), "w") as handle:
            handle.write(plugin + "\n")

    def test_tested_mycelium_versions_add_no_notice(self):
        for version in ("0.9.3", "0.11.0"):
            shutil.rmtree(os.path.join(self.root, ".mycelium"), ignore_errors=True)
            self.mycelium(version)
            self.assertNotIn("Mycelium", run(self.root, "--dry-run"), version)

    def test_integrated_lucid_lab_pointer_adds_no_notice(self):
        plugin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, plugin)
        os.mkdir(os.path.join(plugin, ".claude-plugin"))
        with open(os.path.join(plugin, ".claude-plugin", "plugin.json"), "w") as handle:
            json.dump({"name": "lucid-lab", "version": "1.0.0-rc.1"}, handle)
        os.mkdir(os.path.join(self.root, ".mycelium"))
        with open(os.path.join(self.root, ".mycelium", "plugin-root"), "w") as handle:
            handle.write(plugin + "\n")
        self.assertNotIn("note: Mycelium", run(self.root, "--dry-run"))

    def test_untested_mycelium_version_is_named_once_with_the_tested_ones(self):
        self.mycelium("0.8.1")
        out = run(self.root)
        self.assertEqual(out.count("note: Mycelium 0.8.1 is installed here; lucid-lab was tested with "
                                   "0.9.3, 0.11.0."), 1, out)
        self.assertIn("note: Mycelium 0.8.1", run(self.root), "also when the gate is already on")

    def test_a_preset_writes_only_its_name_so_a_hand_edit_takes_full_effect(self):
        run(self.root, "--preset", "minimal")
        self.assertEqual(json.loads(read(self.gate_json)), {"preset": "minimal"})

    def test_no_mycelium_says_nothing(self):
        self.assertNotIn("Mycelium", run(self.root))

    def test_unreadable_mycelium_version_is_said_not_assumed_fine(self):
        self.mycelium(None)
        self.assertIn("could not read Mycelium's version", run(self.root))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".mycelium", "anything-else")))

    def test_defaults_write_empty_config_and_ignore_line(self):
        os.mkdir(os.path.join(self.root, "analysis"))
        out = run(self.root)
        self.assertEqual(json.loads(read(self.gate_json)), {})
        self.assertIn(".lucid-lab/\n", read(self.ignore))
        self.assertNotIn("WARNING", out)

    def test_second_run_changes_nothing(self):
        run(self.root, "--hours", "12")
        before = (read(self.gate_json), read(self.ignore))
        out = run(self.root, "--hours", "9999", "--paths", "nothing/**")
        self.assertIn("already gated", out)
        self.assertEqual((read(self.gate_json), read(self.ignore)), before)

    def test_nested_repo_under_gated_parent_is_already_gated(self):
        run(self.root)
        child = os.path.join(self.root, "sub")
        os.mkdir(child)
        self.assertIn("already gated", run(child))
        self.assertFalse(os.path.exists(os.path.join(child, ".lucid-lab")))

    def test_gitignore_without_trailing_newline(self):
        with open(self.ignore, "w") as handle:
            handle.write("*.pyc")
        run(self.root)
        lines = read(self.ignore).splitlines()
        self.assertEqual(lines[0], "*.pyc")
        self.assertIn(".lucid-lab/", lines)

    def test_existing_ignore_line_not_duplicated(self):
        with open(self.ignore, "w") as handle:
            handle.write(".lucid-lab\n")
        run(self.root)
        self.assertEqual(read(self.ignore), ".lucid-lab\n")

    def test_options_and_warning(self):
        out = run(self.root, "--paths", "scripts/**", "--commands", "sbatch", "--hours", "8")
        self.assertEqual(json.loads(read(self.gate_json)),
                         {"gated_paths": ["scripts/**"], "gated_commands": ["sbatch"],
                          "approval_hours": 8})
        self.assertIn("WARNING", out)

    def test_glob_free_folder_pattern_is_warned_about(self):
        os.makedirs(os.path.join(self.root, "analysis", "x"))
        self.assertIn("without a glob", run(self.root, "--paths", "analysis", "--dry-run"))
        self.assertNotIn("without a glob", run(self.root, "--paths", "analysis/**", "--dry-run"))

    def test_non_utf8_gitignore_does_not_abort_init(self):
        with open(self.ignore, "wb") as handle:
            handle.write(b"# caf\xe9\n*.pyc")
        run(self.root)
        with open(self.ignore, "rb") as handle:
            self.assertEqual(handle.read(), b"# caf\xe9\n*.pyc\n# lucid-lab approval gate: "
                             b"short-lived execution state\n.lucid-lab/\n# lucid-lab analysis-report artifact: "
                             b"the evaluation page, not a record\n.lucid-lab-artifacts/\n# lucid-lab verify: write lock and "
                             b"in-flight transaction, never committed\n**/provenance/.publish.lock\n"
                             b"**/provenance/.transactions/\n")

    def test_dry_run_writes_nothing(self):
        run(self.root, "--dry-run")
        self.assertEqual(os.listdir(self.root), [])

    def test_zero_hours_is_accepted(self):
        run(self.root, "--hours", "0")
        with open(os.path.join(self.root, ".lucid-lab", "gate.json")) as handle:
            self.assertEqual(json.load(handle)["approval_hours"], 0)

    def test_invalid_hours_are_usage_errors_without_writes(self):
        for hours in ("nan", "inf", "-inf", "-1"):
            with open(SCRIPT) as source:
                proc = subprocess.run([sys.executable, "-", "--root", self.root,
                                       "--hours=" + hours], stdin=source,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      universal_newlines=True)
            self.assertEqual(proc.returncode, 2, hours)
            self.assertIn("--hours must be finite and 0 or more", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(os.listdir(self.root), [], hours)

    def test_gate_denies_after_init(self):
        os.mkdir(os.path.join(self.root, "analysis"))
        with open(os.path.join(self.root, "analysis", "x.py"), "w") as handle:
            handle.write("print(1)\n")
        run(self.root)
        event = {"cwd": self.root, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                 "tool_input": {"command": "python3 analysis/x.py"}}
        out = subprocess.run([sys.executable, GATE, "tool"], input=json.dumps(event),
                             stdout=subprocess.PIPE, universal_newlines=True).stdout
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def fake(self, name, output, code=0):
        path = os.path.join(self.root, name)
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\nprintf '%s' '{}'\nexit {}\n".format(output, code))
        os.chmod(path, 0o755)
        return path

    def test_tools_fall_back_to_the_env_rscript(self):
        rscript = self.fake("rscript-env", "0.1.1")
        bindir = os.path.join(self.root, "env", "bin")
        os.makedirs(bindir)
        os.replace(rscript, os.path.join(bindir, "Rscript"))
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("env:\n  manager: conda\n  prefix: env\n")
        out = run(self.root, "--tools", "--scilintr", self.fake("lint", ""))
        self.assertEqual(json.loads(read(os.path.join(self.root, ".lucid-lab", "tools.json")))["rscript"],
                         os.path.join(bindir, "Rscript"), out)

    def test_tools_are_recorded_beside_an_existing_gate(self):
        run(self.root)
        gate_before = read(self.gate_json)
        python, rscript = self.fake("lint", ""), self.fake("rs", "0.1.1")
        out = run(self.root, "--tools", "--scilintr", python, "--rscript", rscript)
        self.assertIn("already gated", out)
        self.assertEqual(json.loads(read(os.path.join(self.root, ".lucid-lab", "tools.json"))),
                         {"scilintr": python, "rscript": rscript, "scilintr_r": "0.1.1", "schema_version": 1})
        self.assertEqual(read(self.gate_json), gate_before)

    def test_nonobject_gate_is_reported_without_overwriting_it(self):
        os.mkdir(os.path.dirname(self.gate_json))
        for value in (None, [], "enabled"):
            with open(self.gate_json, "w") as handle:
                json.dump(value, handle)
            with open(SCRIPT) as source:
                proc = subprocess.run([sys.executable, "-", "--root", self.root], stdin=source,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      universal_newlines=True)
            self.assertEqual(proc.returncode, 1, value)
            self.assertIn("gate.json unreadable", proc.stdout)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertEqual(json.loads(read(self.gate_json)), value)
            self.assertFalse(os.path.exists(self.ignore))

    def test_nonobject_tools_are_reported_and_replaced_with_checked_tools(self):
        run(self.root)
        path = os.path.join(self.root, ".lucid-lab", "tools.json")
        for value in (None, [], "tools"):
            with open(path, "w") as handle:
                json.dump(value, handle)
            out = run(self.root, "--tools", "--scilintr", self.fake("lint", ""),
                      "--rscript", self.fake("rs", "0.1.1"))
            self.assertIn("tools.json", out)
            self.assertIn("not a JSON object", out)
            self.assertEqual(json.loads(read(path))["scilintr_r"], "0.1.1")

    def test_a_tool_that_does_not_work_is_reported_and_not_recorded(self):
        run(self.root)
        broken, no_package = self.fake("lint", "boom", 1), self.fake("rs", "there is no package", 1)
        out = run(self.root, "--tools", "--scilintr", broken, "--rscript", no_package)
        self.assertIn("scilintr (Python) not found or not working", out)
        self.assertIn("scilintr (R) not found or not working", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab", "tools.json")))

    def test_a_tools_file_without_the_marker_is_read_and_rewritten_with_it(self):  # UD-63; the 0.39.1 file has none
        run(self.root)
        path = os.path.join(self.root, ".lucid-lab", "tools.json")
        old = self.fake("old-rs", "0.1.1")
        with open(path, "w") as handle:
            json.dump({"rscript": old, "scilintr_r": "0.1.1"}, handle)
        python = self.fake("lint", "")
        run(self.root, "--tools", "--scilintr", python, "--rscript", self.fake("bad", "", 1))
        self.assertEqual(json.loads(read(path)),
                         {"rscript": old, "scilintr_r": "0.1.1", "scilintr": python, "schema_version": 1})

    def test_no_working_tool_writes_no_file_and_the_marker_alone_does_not_count(self):  # UD-63
        run(self.root)
        path = os.path.join(self.root, ".lucid-lab", "tools.json")
        broken = self.fake("lint", "boom", 1)
        run(self.root, "--tools", "--scilintr", broken, "--rscript", broken)
        self.assertFalse(os.path.exists(path))
        with open(path, "w") as handle:  # a file that holds only the marker is left as it is
            json.dump({"schema_version": 1}, handle)
        before = read(path)
        run(self.root, "--tools", "--scilintr", broken, "--rscript", broken)
        self.assertEqual(read(path), before)

    def test_working_tool_keeps_the_other_recorded_path(self):
        run(self.root)
        python, rscript = self.fake("lint", ""), self.fake("rs", "0.1.1")
        run(self.root, "--tools", "--scilintr", python, "--rscript", rscript)
        run(self.root, "--tools", "--scilintr", python, "--rscript", self.fake("bad", "", 1))
        tools = json.loads(read(os.path.join(self.root, ".lucid-lab", "tools.json")))
        self.assertEqual(tools["rscript"], rscript)

    def test_fresh_init_with_tools_and_dry_run(self):
        python = self.fake("lint", "")
        out = run(self.root, "--tools", "--scilintr", python, "--rscript", self.fake("bad", "", 1), "--dry-run")
        self.assertIn("would write", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".lucid-lab")))

    def test_preset_strict_effective_config_in_dry_run_and_existing_gate(self):
        dry = run(self.root, "--preset", "strict", "--dry-run")
        eff_line = [ln for ln in dry.splitlines() if ln.startswith("effective config: ")][0]
        eff = json.loads(eff_line.split("effective config: ", 1)[1])
        self.assertEqual(eff["preset"], "strict")
        self.assertEqual(eff["on_error"], "deny")
        self.assertEqual(eff["loops"], "block")
        self.assertEqual(eff["companions"], "block")
        self.assertTrue(eff["confirm_writes"])
        self.assertEqual(eff["lint_before_run"], "block")
        self.assertTrue(eff["lint_before_stop"])
        self.assertEqual(os.listdir(self.root), [])

        run(self.root, "--preset", "strict")
        self.assertEqual(json.loads(read(self.gate_json)), {"preset": "strict"})
        again = run(self.root)
        self.assertIn("already gated", again)
        eff2_line = [ln for ln in again.splitlines() if ln.startswith("effective config: ")][0]
        eff2 = json.loads(eff2_line.split("effective config: ", 1)[1])
        self.assertEqual(eff2["on_error"], "deny")
        self.assertEqual(eff2["loops"], "block")

    def test_harness_flag_creates_only_if_absent_normalizes_and_honors_dry_run(self):
        harness_path = os.path.join(self.root, ".lucid-lab", "harness.json")

        # Dry run on fresh repo writes nothing.
        dry = run(self.root, "--harness", "supervised", "--enforcement", "shadow", "--dry-run")
        self.assertIn("would create", dry)
        self.assertIn("harness.json", dry)
        self.assertEqual(os.listdir(self.root), [])

        # Fresh init with --harness standard normalizes to autonomy="default".
        out = run(self.root, "--harness", "standard")
        self.assertIn("created", out)
        doc = json.loads(read(harness_path))
        self.assertEqual(doc["schema"], "lucid-lab.harness.v1")
        self.assertEqual(doc["schema_version"], 1)
        self.assertEqual(doc["autonomy"], "default")
        self.assertNotIn("profile", doc)
        self.assertEqual(doc["enforcement"], "enforce")
        self.assertEqual(doc["write_scope"]["mode"], "off")

        # Never overwrites an existing harness.json; directs user to typed `mode harness ...`.
        before = read(harness_path)
        second = run(self.root, "--harness", "airlock", "--enforcement", "shadow")
        self.assertIn("already exists", second)
        self.assertIn("mode harness", second)
        self.assertEqual(read(harness_path), before)

        # Works on an existing gate when harness.json is absent.
        os.remove(harness_path)
        gate_before = read(self.gate_json)
        added = run(self.root, "--harness", "airlock", "--enforcement", "shadow")
        self.assertIn("already gated", added)
        self.assertIn("created", added)
        self.assertEqual(read(self.gate_json), gate_before)
        doc2 = json.loads(read(harness_path))
        self.assertEqual(doc2["autonomy"], "airlock")
        self.assertEqual(doc2["enforcement"], "shadow")
        self.assertEqual(doc2["write_scope"]["mode"], "plan")
        self.assertEqual(doc2["spawns"]["max_total_spawns"], 12)

    def test_enforcement_requires_harness_and_is_forbidden_with_diagnose(self):
        for bad_args in (
            ["--enforcement", "shadow"],
            ["--diagnose", "--harness", "supervised"],
            ["--diagnose", "--harness", "supervised", "--enforcement", "shadow"],
        ):
            with open(SCRIPT) as source:
                proc = subprocess.run([sys.executable, "-", "--root", self.root] + bad_args,
                                      stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      universal_newlines=True)
            self.assertEqual(proc.returncode, 2, bad_args)
            self.assertEqual(os.listdir(self.root), [], bad_args)


class DiagnoseTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.state = os.path.join(self.root, ".lucid-lab")

    def diagnose(self, *args, **env):
        with open(SCRIPT) as source:
            return subprocess.check_output(
                [sys.executable, "-", "--root", self.root, "--diagnose", "--plugin-root", PLUGIN] + list(args),
                stdin=source, universal_newlines=True, env=dict(os.environ, **env))

    def listing(self):
        found = {}
        for folder, dirs, files in os.walk(self.root):
            for name in dirs + files:
                path = os.path.join(folder, name)
                found[path] = os.lstat(path).st_mtime_ns
        return found

    def state_file(self, name, text):
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, name), "w") as handle:
            handle.write(text)

    def test_defaults_mirror_the_gate_and_cover_every_key(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("gate_init_under_test", SCRIPT)
        init = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(init)
        spec = importlib.util.spec_from_file_location("gate_under_test", GATE)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        schema_path = os.path.join(PLUGIN, "hooks", "config_schema.py")
        spec = importlib.util.spec_from_file_location("config_schema_under_test", schema_path)
        config_schema = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(config_schema)
        self.assertIsNotNone(init._config_schema)
        self.assertEqual(init.DEFAULTS, config_schema.DEFAULTS)
        self.assertEqual(init.PRESETS, config_schema.PRESETS)
        self.assertEqual(init._FALLBACK_DEFAULTS, config_schema.DEFAULTS)
        self.assertEqual(init._FALLBACK_PRESETS, config_schema.PRESETS)
        self.assertEqual(set(init.CONFIG_RULES), set(config_schema.CONFIG_RULES))
        self.assertEqual(set(init._FALLBACK_CONFIG_RULES), set(config_schema.CONFIG_RULES))
        self.assertEqual(gate.DEFAULTS, config_schema.DEFAULTS)
        self.assertEqual(gate.PRESETS, config_schema.PRESETS)
        hooks_dir = os.path.join(PLUGIN, "hooks")
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import config_schema as live_schema
        import gate as live_gate
        self.assertIs(live_gate.DEFAULTS, live_schema.DEFAULTS)
        self.assertIs(live_gate.PRESETS, live_schema.PRESETS)
        # Stdin fallback works cleanly when no plugin-root env var or --plugin-root is set.
        clean_env = {k: v for k, v in os.environ.items()
                     if k not in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT")}
        with open(SCRIPT) as source:
            stdin_out = subprocess.check_output(
                [sys.executable, "-", "--root", self.root, "--preset", "strict", "--dry-run"],
                stdin=source, universal_newlines=True, env=clean_env,
            )
        self.assertIn('"on_error": "deny"', stdin_out)
        with open(SCRIPT) as source:
            env_out = subprocess.check_output(
                [sys.executable, "-", "--root", self.root, "--preset", "strict", "--dry-run"],
                stdin=source, universal_newlines=True, env=dict(clean_env, LL_PLUGIN_ROOT=PLUGIN),
            )
        self.assertEqual(env_out, stdin_out)
        self.assertEqual(set(init.DEFAULTS), set(init.CONFIG_RULES))
        for key, value in gate.DEFAULTS.items():
            self.assertEqual(init.DEFAULTS[key], value, key)
        # defaults the gate applies inline (config.get(key, default)), not in gate.DEFAULTS
        for key, value in {"card_lint": True, "lint_on_write": True, "focus_notices": False,
                           "on_error": "allow"}.items():
            self.assertEqual(init.DEFAULTS[key], value, key)
        self.assertEqual(init.PRESETS, gate.PRESETS)
        harness_path = os.path.join(PLUGIN, "hooks", "harness.py")
        spec = importlib.util.spec_from_file_location("harness_under_test", harness_path)
        harness_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(harness_mod)
        self.assertEqual(init.HARNESS_PROFILES, harness_mod.AUTONOMY_LEVELS)
        models_path = os.path.join(PLUGIN, "hooks", "model_tier.py")
        spec = importlib.util.spec_from_file_location("model_tier_under_test", models_path)
        models_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(models_mod)
        self.assertEqual(init.MODELS_VALID_TIERS, models_mod.VALID_TIERS)

    def test_docs_list_every_key_the_gate_reads_and_state_the_count(self):
        import importlib.util
        import re
        spec = importlib.util.spec_from_file_location("gate_init_docs", SCRIPT)
        init = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(init)
        docs = os.path.join(PLUGIN, "docs", "reference")
        text = read(os.path.join(docs, "gate-json.md"))
        table = text.split("## The ", 1)[1]
        count = int(table.split(" keys", 1)[0])
        documented = set(re.findall(r"^\| `([a-z_]+)` \|", table.split("### Notes", 1)[0], re.M))
        # step_format is read by new-analysis, not by the gate, and has no CONFIG_RULES entry
        self.assertEqual(documented, set(init.CONFIG_RULES) | {"step_format"})
        self.assertEqual(count, len(documented))
        self.assertIn("the {} keys".format(count), read(os.path.join(docs, "state-files.md")))
        self.assertIn("all {} settings".format(count), read(os.path.join(docs, "index.md")))

    def test_init_doc_names_the_off_switch(self):
        text = read(os.path.join(PLUGIN, "docs", "reference", "skills", "init.md"))
        self.assertNotIn('There is no "off" command', text)
        self.assertIn("`gate off`", text)

    def test_diagnose_shows_every_key_with_its_default(self):
        out = self.diagnose()
        for key in ("card_coverage", "card_lint", "lint_on_write", "pin_scripts", "focus_notices"):
            self.assertIn("  " + key + ": ", out)
        self.assertIn("card_coverage: true  (default)", out)
        self.assertIn("focus_notices: false  (default)", out)

    def test_an_invalid_confirm_writes_is_flagged_and_false_is_the_default(self):
        self.assertIn("confirm_writes: false  (default)", self.diagnose())
        self.state_file("gate.json", json.dumps({"confirm_writes": "yes"}))
        self.assertIn('PROBLEM confirm_writes: "yes" is invalid; the gate wants true or false, and uses off.',
                      self.diagnose())

    def test_optional_limits_accept_null_and_explain_off(self):
        for config in ({}, {"max_runs_per_approval": None, "checkpoint_steps": None},
                       {"max_runs_per_approval": 2, "checkpoint_steps": 0}):
            with self.subTest(config=config):
                self.state_file("gate.json", json.dumps(config))
                before = self.listing()
                out = self.diagnose()
                self.assertNotIn("PROBLEM", out)
                self.assertIn("null means no run limit for max_runs_per_approval", out)
                self.assertIn("no checkpoint for checkpoint_steps", out)
                self.assertIn("checkpoint_steps: 0 also turns checkpoints off", out)
                self.assertEqual(self.listing(), before)

    def test_optional_limits_still_flag_invalid_values(self):
        for key, values in (("max_runs_per_approval", [0, -1, True, 1.5, "2"]),
                            ("checkpoint_steps", [-1, False, 1.5, "2"])):
            for value in values:
                with self.subTest(key=key, value=value):
                    self.state_file("gate.json", json.dumps({key: value}))
                    self.assertIn("PROBLEM " + key + ":", self.diagnose())

    def test_step_format_is_not_flagged_as_a_typo(self):
        self.state_file("gate.json", json.dumps({"step_format": "marimo"}))
        out = self.diagnose()
        self.assertIn("step_format: \"marimo\" (new-analysis default step format", out)
        self.assertNotIn("PROBLEM step_format", out)

    def test_diagnose_reports_the_env_pointer(self):
        self.assertIn("environment: no lucid-coder.yaml", self.diagnose())  # control: absent
        python = os.path.join(self.root, "python")
        open(python, "w").close()
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("env:\n  r: /nowhere/Rscript  # comment\n  python: {}\n".format(python))
        out = self.diagnose()
        self.assertIn("r /nowhere/Rscript (PROBLEM: not a file)", out)
        self.assertIn("python {} (found)".format(python), out)

    def test_diagnose_reads_the_pixi_form_without_a_false_problem(self):
        prefix = os.path.join(self.root, ".pixi", "envs", "dev", "bin")
        for tool in ("Rscript", "python"):
            os.makedirs(prefix, exist_ok=True)
            open(os.path.join(prefix, tool), "w").close()
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("version: 1\nenv:\n  manager: pixi\n  name: dev\n  prefix: .pixi/envs/dev\n"
                         "run_dir_root: results\n")
        out = self.diagnose()
        self.assertIn("r {} (found, from the prefix)".format(os.path.join(prefix, "Rscript")), out)
        self.assertIn("python {} (found, from the prefix)".format(os.path.join(prefix, "python")), out)
        self.assertNotIn("PROBLEM: names no r or python", out)
        self.assertNotIn("environment: " + os.path.join(self.root, "lucid-coder.yaml") + ": PROBLEM", out)

    def test_diagnose_reports_a_missing_prefix_tool_without_calling_it_a_problem(self):
        prefix = os.path.join(self.root, "env", "bin")
        os.makedirs(prefix)
        open(os.path.join(prefix, "python"), "w").close()
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("env:\n  manager: conda\n  prefix: env\n")
        out = self.diagnose()
        self.assertIn("python {} (found, from the prefix)".format(os.path.join(prefix, "python")), out)
        self.assertIn("r not found at {}".format(os.path.join(prefix, "Rscript")), out)
        self.assertNotIn("PROBLEM", out.split("environment:")[1].splitlines()[0])

    def test_diagnose_reads_only_the_env_block(self):
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("packages:\n  python: /not/this\nenv:\n  r: /nowhere/Rscript\n")
        out = self.diagnose()
        self.assertNotIn("/not/this", out)
        self.assertIn("r /nowhere/Rscript (PROBLEM: not a file)", out)

    def test_diagnose_with_only_manager_and_name_names_the_problem(self):
        with open(os.path.join(self.root, "lucid-coder.yaml"), "w") as handle:
            handle.write("env:\n  manager: conda\n  name: R4\n")
        self.assertIn("PROBLEM: names no r or python", self.diagnose())

    def test_diagnose_writes_nothing_with_or_without_state(self):
        before = self.listing()
        out = self.diagnose()
        self.assertIn("gate: off here", out)
        self.assertEqual(self.listing(), before)
        self.assertFalse(os.path.exists(self.state))
        self.state_file("gate.json", "{}")
        self.state_file("receipts.jsonl", json.dumps({"host": "codex", "exit_status": 0, "kind": "sbatch"}) + "\n")
        self.state_file("gate-errors.jsonl", json.dumps({"event": "tool", "error": "boom", "decision": "allow"}) + "\n")
        before = self.listing()
        out = self.diagnose()
        self.assertEqual(self.listing(), before)
        self.assertIn("gate: on", out)
        self.assertIn("host codex; exit_status present: 0", out)
        self.assertIn("last gate error: tool hook, decision allow: boom", out)

    def test_invalid_config_value_and_unknown_key_are_flagged(self):
        self.state_file("gate.json", json.dumps({"approval_hours": -3, "lint_before_run": "sometimes",
                                                 "gated_pahts": ["x"], "pin_scripts": False}))
        out = self.diagnose()
        self.assertIn("PROBLEM approval_hours: -3 is invalid; the gate wants a number of 0 or more, and uses the default.", out)
        self.assertIn('PROBLEM lint_before_run: "sometimes" is invalid', out)
        self.assertIn("and uses off.", out)
        self.assertIn("PROBLEM gated_pahts: not a key this gate reads", out)
        self.assertNotIn("PROBLEM pin_scripts", out)
        self.assertIn("gated_paths: [\"analysis/**\", \"nbs/**\"]  (default)", out)

    def test_huge_integer_and_unchecked_list_keys_are_reported_honestly(self):
        self.state_file("gate.json", '{"approval_hours": 1' + "0" * 400 + ', "gated_commands": 5}')
        out = self.diagnose()
        self.assertIn("PROBLEM approval_hours:", out)
        self.assertIn("the gate wants a number of 0 or more, and uses the default.", out)
        import importlib.util
        spec = importlib.util.spec_from_file_location("gate_huge_number", GATE)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        self.assertEqual(gate.load_config(self.root)["approval_hours"], gate.DEFAULTS["approval_hours"])
        self.assertIn("PROBLEM gated_commands: 5 is invalid; the gate wants a list of strings, and uses nothing: "
                      "the gate does not check it", out)

    def test_unreadable_gate_json_is_reported_with_exit_zero(self):
        self.state_file("gate.json", "[1]")
        self.assertIn("gate.json unreadable: expected a JSON object", self.diagnose())

    def test_missing_linter_is_reported(self):
        out = self.diagnose(PATH=self.root)
        self.assertIn("scilintr: not on PATH", out)
        self.assertIn("sacct: not on PATH", out)
        self.assertIn("Rscript: not on PATH", out)

    def test_works_without_mycelium_and_with_one(self):
        self.assertIn("mycelium: none found here", self.diagnose())
        plugin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, plugin)
        os.mkdir(os.path.join(plugin, ".claude-plugin"))
        with open(os.path.join(plugin, ".claude-plugin", "plugin.json"), "w") as handle:
            json.dump({"version": "0.11.0"}, handle)
        os.mkdir(os.path.join(self.root, ".mycelium"))
        with open(os.path.join(self.root, ".mycelium", "plugin-root"), "w") as handle:
            handle.write(plugin)
        self.assertIn("mycelium: 0.11.0 at " + plugin + " (tested)", self.diagnose())

    def test_diagnose_reads_antigravity_root_manifest_and_hooks(self):
        plugin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, plugin)
        with open(os.path.join(plugin, "plugin.json"), "w") as handle:
            json.dump({"version": "0.11.0"}, handle)
        os.mkdir(os.path.join(self.root, ".mycelium"))
        with open(os.path.join(self.root, ".mycelium", "plugin-root"), "w") as handle:
            handle.write(plugin)
        out = self.diagnose()
        self.assertIn("mycelium: 0.11.0 at " + plugin + " (tested)", out)
        self.assertIn("./hooks.json: 6 events registered: PostInvocation, PostToolUse, PreInvocation, PreToolUse, SessionStart, Stop", out)

    def test_missing_plugin_root_is_said_and_the_caveat_always_printed(self):
        with open(SCRIPT) as source:
            out = subprocess.check_output([sys.executable, "-", "--root", self.root, "--diagnose"], stdin=source,
                                          universal_newlines=True,
                                          env={k: v for k, v in os.environ.items()
                                               if k not in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT")})
        self.assertIn("hooks: plugin root not found", out)
        self.assertIn("does not prove the host has enabled or trusted the hooks", out)

    def test_diagnose_checks_opencode_mode_harness_and_models_readonly(self):
        # 1. Real plugin root reports opencode/index.js (--all wired) and opencode/package.json cleanly.
        self.state_file("gate.json", "{}")
        os.makedirs(os.path.join(self.state, "mode"), exist_ok=True)
        with open(os.path.join(self.state, "mode", "repo.json"), "w") as handle:
            json.dump({"mode": "explore", "safety_floor": "standard", "episode_id": "exp-20261230-aaaaaa"}, handle)
        with open(os.path.join(self.state, "mode", "s-ok.json"), "w") as handle:
            json.dump({"mode": "mindful"}, handle)
        with open(os.path.join(self.state, "mode", "s-bad.json"), "w") as handle:
            handle.write("{corrupt")
        self.state_file("off.json", "{}\n")
        os.makedirs(os.path.join(self.state, "explore-grants"), exist_ok=True)
        with open(os.path.join(self.state, "explore-grants", "s1.json"), "w") as handle:
            json.dump({"granted_at": 1}, handle)
        self.state_file("harness.json", json.dumps({
            "schema": "lucid-lab.harness.v1",
            "schema_version": 1,
            "profile": "supervised",
            "enforcement": "enforce",
            "bogus_key": 1,
        }))
        self.state_file("models.json", json.dumps({
            "schema": "lucid-lab.models.v1",
            "schema_version": 1,
            "default_tier": "ultra",
            "auto_route_swarm": "yes",
            "tiers": {"flash": {"swarm_model": ""}},
        }))
        before = self.listing()
        clean_env = {k: "" for k in ("LL_PARENT_MODEL", "ANTIGRAVITY_MODEL", "CLAUDE_MODEL", "ANTHROPIC_MODEL", "OPENAI_MODEL")}
        out = self.diagnose(**clean_env)
        self.assertEqual(self.listing(), before)

        # OpenCode checks
        self.assertIn("opencode/index.js: present (--all wired)", out)
        self.assertIn("opencode/package.json: lucid-lab-opencode-plugin", out)
        # Mode state checks
        self.assertIn("mode/repo.json: mode=explore", out)
        self.assertIn("mode/<sid>.json: 1 active session file(s) (0 explore, 1 mindful)", out)
        self.assertIn("PROBLEM mode/s-bad.json: corrupt JSON", out)
        self.assertIn("off.json: present", out)
        self.assertIn("explore-grants/: 1 legacy session grant file(s)", out)
        # Harness checks
        self.assertIn("autonomy=supervised", out)
        self.assertIn('PROBLEM harness.json: deprecated key "profile"', out)
        self.assertIn("PROBLEM harness.json: unknown key 'bogus_key'", out)
        self.assertIn("PROBLEM harness.json: require_cross_vendor_judge=true with unresolved parent_model", out)
        # Models checks
        self.assertIn("PROBLEM models.json: invalid default_tier 'ultra'", out)
        self.assertIn("PROBLEM models.json: auto_route_swarm must be a boolean", out)
        self.assertIn("PROBLEM models.json: tiers.flash.swarm_model must be a non-empty string or null", out)

        # 2. Valid canonical harness.json + valid models.json + clean mode -> zero PROBLEM lines.
        os.remove(os.path.join(self.state, "mode", "s-bad.json"))
        self.state_file("harness.json", json.dumps({
            "schema": "lucid-lab.harness.v1",
            "schema_version": 1,
            "autonomy": "supervised",
            "enforcement": "shadow",
            "parent_model": "claude-opus-4",
        }))
        self.state_file("models.json", json.dumps({
            "schema": "lucid-lab.models.v1",
            "schema_version": 1,
            "default_tier": "flash",
            "auto_route_swarm": True,
            "tiers": {"flash": {"swarm_model": "gemini-2.5-flash"}},
        }))
        out_ok = self.diagnose(**clean_env)
        self.assertNotIn("PROBLEM", out_ok)
        self.assertIn("parent_model: claude-opus-4 (harness.json)", out_ok)
        self.assertIn("tiers=flash=gemini-2.5-flash", out_ok)

        # 3. Synthetic plugin root missing `--all` and missing opencode/package.json flags PROBLEM.
        fake_plugin = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, fake_plugin)
        os.makedirs(os.path.join(fake_plugin, "hooks"))
        os.makedirs(os.path.join(fake_plugin, "opencode"))
        with open(os.path.join(fake_plugin, "hooks", "hooks.json"), "w") as handle:
            json.dump({"hooks": {}}, handle)
        with open(os.path.join(fake_plugin, "hooks", "codex.json"), "w") as handle:
            json.dump({"hooks": {}}, handle)
        with open(os.path.join(fake_plugin, "opencode", "index.js"), "w") as handle:
            handle.write('spawn("sh", [paths.py, paths.gate, "--host", "opencode", action])\n')
        with open(SCRIPT) as source:
            out_bad_oc = subprocess.check_output(
                [sys.executable, "-", "--root", self.root, "--diagnose", "--plugin-root", fake_plugin],
                stdin=source, universal_newlines=True,
            )
        self.assertIn("opencode/index.js: PROBLEM present, but --all is not wired", out_bad_oc)
        self.assertIn("opencode/package.json: PROBLEM missing", out_bad_oc)

    def test_diagnose_with_a_changing_option_is_a_usage_error(self):
        with open(SCRIPT) as source:
            proc = subprocess.run([sys.executable, "-", "--root", self.root, "--diagnose", "--hours", "5"],
                                  stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(os.listdir(self.root), [])


class StateFileClashTest(unittest.TestCase):
    def test_regular_file_named_state_dir_is_a_one_line_error(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        with open(os.path.join(root, ".lucid-lab"), "w") as handle:
            handle.write("x")
        with open(SCRIPT) as source:
            proc = subprocess.run([sys.executable, "-", "--root", root], stdin=source,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
