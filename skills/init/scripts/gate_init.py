"""Turn on the lucid-lab approval gate in a repository.

Run from stdin so Mycelium's hooks stay closed:
    <plugin>/hooks/llpy - [--root DIR] [--paths GLOB ...] [--commands CMD ...] [--hours N] [--dry-run]
        [--harness default|supervised|airlock [--enforcement enforce|shadow]]
        [--tools [--scilintr PATH] [--rscript PATH]] < gate_init.py
    <plugin>/hooks/llpy - --diagnose [--root DIR] [--plugin-root DIR] < gate_init.py


Creates .lucid-lab/gate.json and ignores .lucid-lab/ in .gitignore.
Never changes an existing gate.json: after init, the gate's settings are the
user's to edit by hand. `--harness` creates `.lucid-lab/harness.json` only if
absent (never overwrites an existing file; use typed `mode harness ...` in chat
to change it). `--tools` also records where the scilintr linters are in
.lucid-lab/tools.json (separate from gate.json, so it works on a gate that is
already on). `--diagnose` only reads and reports (effective config, hook registrations,
active mode, harness.json, models.json, Mycelium version, available tools, last observed
receipt and gate error); it writes nothing. Stdlib-only; runs on Python 3.12+.
"""

import argparse
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

STATE_DIR = ".lucid-lab"
TESTED_MYCELIUM = ("0.9.3", "0.11.0")  # the versions whose hooks and files the docs were checked against
IGNORE_LINE = STATE_DIR + "/"
ARTIFACT_DIR = ".lucid-lab-artifacts"  # outside STATE_DIR: the gate denies agent writes there
# Every key gate.json reads, with the default the gate uses. When a plugin root is reachable (run by path,
# `--plugin-root`, or $LL_PLUGIN_ROOT / $CLAUDE_PLUGIN_ROOT / $PLUGIN_ROOT), these are imported directly
# from hooks/config_schema.py; stdin execution without a plugin root falls back to the inline mirrors below,
# and skills/init/tests/test_gate_init.py fails if the two ever drift.
# null: unset (no limit / off).
_FALLBACK_DEFAULTS = {
    "gated_paths": ["analysis/**", "nbs/**"],
    "gated_commands": ["sbatch", "snakemake", "nextflow"],
    "approval_hours": 24,
    "pin_hash_mb": 200,
    "pin_seconds": 5,
    "scan_seconds": 5,
    "scan_mtime_filter": False,
    "planning_line": True,
    "where_mycelium": False,
    "pin_scripts": True,
    "card_lint": True,
    "card_coverage": True,
    "focus_notices": False,
    "confirm_writes": False,
    "lint_on_write": True,
    "lint_before_stop": False,
    "lint_before_run": False,
    "loops": "off",
    "companions": "warn",
    "on_error": "allow",
    "max_runs_per_approval": None,
    "checkpoint_steps": None,
    "dev_packages": [],
    "preset": "standard",
}
# config_schema.PRESETS, mirrored like DEFAULTS for stdin fallback. init writes only the preset's name:
# a written key would override the preset after the user edits "preset" by hand.
_FALLBACK_PRESETS = {
    "standard": {},
    "strict": {"on_error": "deny", "lint_before_run": "block", "lint_before_stop": True,
               "confirm_writes": True, "loops": "block", "companions": "block"},
    "minimal": {"pin_scripts": False, "card_lint": False, "card_coverage": False,
                "lint_on_write": False, "companions": "off"},
}


def _argv_plugin_root(argv):
    for i, token in enumerate(argv):
        if token == "--plugin-root" and i + 1 < len(argv):
            return argv[i + 1]
        if token.startswith("--plugin-root="):
            return token.split("=", 1)[1]
    return None


def _load_config_schema(plugin_root=None):
    """Import hooks/config_schema.py when a plugin root is reachable; return None for pure-stdin fallback."""
    candidates = []
    if plugin_root:
        candidates.append(plugin_root)
    cli_root = _argv_plugin_root(sys.argv[1:])
    if cli_root:
        candidates.append(cli_root)
    for name in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT"):
        if os.environ.get(name):
            candidates.append(os.environ[name])
    here = globals().get("__file__")
    if isinstance(here, str) and os.path.isfile(here):
        candidates.append(os.path.abspath(os.path.join(os.path.dirname(here), "..", "..", "..")))
    for candidate in candidates:
        path = os.path.join(os.path.abspath(candidate), "hooks", "config_schema.py")
        if not os.path.isfile(path):
            continue
        prev = sys.dont_write_bytecode
        try:
            sys.dont_write_bytecode = True  # --diagnose writes nothing
            spec = importlib.util.spec_from_file_location("lucid_lab_config_schema", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        except Exception:
            continue
        finally:
            sys.dont_write_bytecode = prev
    return None


_config_schema = _load_config_schema()
DEFAULTS = _config_schema.DEFAULTS if _config_schema is not None else _FALLBACK_DEFAULTS
PRESETS = _config_schema.PRESETS if _config_schema is not None else _FALLBACK_PRESETS

HARNESS_SCHEMA = "lucid-lab.harness.v1"
HARNESS_ALIASES = {"standard": "default"}
HARNESS_VALID_AUTONOMY = ("default", "supervised", "airlock")
HARNESS_VALID_ENFORCEMENTS = ("enforce", "shadow")
HARNESS_VALID_WRITE_MODES = ("off", "analysis", "plan", "custom")
HARNESS_PROFILES = {
    "default": {
        "write_scope": {"mode": "off", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": None,
            "max_total_spawns": None,
            "max_depth": None,
            "inject_preamble": False,
            "worker_rules_file": None,
            "require_cross_vendor_judge": False,
        },
        "breakpoints": {"between_steps": []},
    },
    "supervised": {
        "write_scope": {"mode": "analysis", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": 6,
            "max_total_spawns": None,
            "max_depth": 1,
            "inject_preamble": True,
            "worker_rules_file": None,
            "require_cross_vendor_judge": True,
        },
        "breakpoints": {"between_steps": []},
    },
    "airlock": {
        "write_scope": {"mode": "plan", "allow_globs": [], "deny_globs": []},
        "spawns": {
            "max_workers_per_turn": 4,
            "max_total_spawns": 12,
            "max_depth": 1,
            "inject_preamble": True,
            "worker_rules_file": None,
            "require_cross_vendor_judge": True,
        },
        "breakpoints": {"between_steps": []},
    },
}
MODELS_SCHEMA = "lucid-lab.models.v1"
MODELS_VALID_TIERS = ("flash_lite", "flash", "pro", "inherit")
PARENT_MODEL_ENVS = ("LL_PARENT_MODEL", "ANTIGRAVITY_MODEL", "CLAUDE_MODEL", "ANTHROPIC_MODEL", "OPENAI_MODEL")


def effective_config(saved):
    """Merge DEFAULTS + PRESETS[preset] + saved (matching hooks/gate.py precedence)."""
    config = dict(DEFAULTS)
    preset = saved.get("preset") if isinstance(saved, dict) else None
    config.update(PRESETS.get(preset, {}) if isinstance(preset, str) else {})
    if isinstance(saved, dict):
        config.update(saved)
    return config


def build_harness_doc(autonomy, enforcement="enforce"):
    """Build a canonical `.lucid-lab/harness.json` document (normalizing `standard` -> `default`)."""
    level = HARNESS_ALIASES.get(autonomy, autonomy)
    if level not in HARNESS_VALID_AUTONOMY:
        raise ValueError("invalid harness autonomy {!r}".format(autonomy))
    enf = enforcement or "enforce"
    if enf not in HARNESS_VALID_ENFORCEMENTS:
        raise ValueError("invalid harness enforcement {!r}".format(enf))
    base = json.loads(json.dumps(HARNESS_PROFILES[level]))
    return {
        "schema": HARNESS_SCHEMA,
        "schema_version": 1,
        "autonomy": level,
        "enforcement": enf,
        "parent_model": None,
        "write_scope": base["write_scope"],
        "spawns": base["spawns"],
        "breakpoints": base["breakpoints"],
    }


def write_harness(root, autonomy, enforcement, dry_run):
    """Create `.lucid-lab/harness.json` ONLY if absent; never overwrites an existing file."""
    path = os.path.join(root, STATE_DIR, "harness.json")
    if os.path.exists(path) or os.path.islink(path):
        print(
            "harness.json already exists at {}: no changes made; type "
            "`mode harness <default|supervised|airlock|enforce|shadow>` in chat to change it.".format(path)
        )
        return
    doc = build_harness_doc(autonomy, enforcement or "enforce")
    if dry_run:
        print("would create {}: {}".format(path, json.dumps(doc, sort_keys=True)))
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".harness.", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    print("created {}: {}".format(path, json.dumps(doc, sort_keys=True)))
    if doc["spawns"].get("require_cross_vendor_judge"):
        print(
            "note: autonomy={} enables cross-vendor judge checks; set `parent_model` in {} "
            "or `LL_PARENT_MODEL` before spawning judge/reviewer roles.".format(doc["autonomy"], path)
        )


def git(root, *args):
    try:
        return subprocess.run(["git", "-C", root] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except OSError:
        return None


def repo_root(start):
    result = git(start, "rev-parse", "--show-toplevel")
    if result is not None and result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    return os.path.abspath(start)


def gated_ancestor(path):
    """Same walk-up as hooks/gate.py find_root: the nearest dir with gate.json."""
    path = os.path.abspath(path)
    while True:
        if os.path.isfile(os.path.join(path, STATE_DIR, "gate.json")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def is_ignored(root):
    result = git(root, "check-ignore", "-q", os.path.join(STATE_DIR, "gate.json"))
    if result is not None and result.returncode in (0, 1):
        return result.returncode == 0
    try:
        with open(os.path.join(root, ".gitignore"), encoding="utf-8", errors="replace") as handle:
            lines = [line.strip() for line in handle]
    except OSError:
        return False
    return any(line in (STATE_DIR, IGNORE_LINE, "/" + STATE_DIR, "/" + IGNORE_LINE)
               for line in lines)


def add_ignore(root):
    path = os.path.join(root, ".gitignore")
    text = b""
    if os.path.exists(path):
        with open(path, "rb") as handle:  # bytes: a non-UTF-8 .gitignore must not abort init
            text = handle.read()
    prefix = "\n" if text and not text.endswith(b"\n") else ""
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(prefix + "# lucid-lab approval gate: short-lived execution state\n"
                     + IGNORE_LINE + "\n"
                     + "# lucid-lab analysis-report artifact: the evaluation page, not a record\n"
                     + ARTIFACT_DIR + "/\n"
                     + "# lucid-lab verify: write lock and in-flight transaction, never committed\n"
                     + "**/provenance/.publish.lock\n**/provenance/.transactions/\n")


def glob_base(pattern):
    base = []
    for part in pattern.split("/"):
        if any(ch in part for ch in "*?["):
            break
        base.append(part)
    return "/".join(base)


def missing_paths(root, patterns):
    return [p for p in patterns if not os.path.isdir(os.path.join(root, glob_base(p) or "."))]


def bare_folders(root, patterns):
    """Patterns with no glob that name a folder (or nothing): the gate matches such a pattern against the
    folder itself, never against the files under it."""
    return [p for p in patterns if glob_base(p) == p and os.path.isdir(os.path.join(root, p or "."))]


def find_tool(flag, env, name):
    """A tool's path: the flag, else the environment variable, else PATH; None when none is set."""
    value = flag or os.environ.get(env) or shutil.which(name)
    return os.path.abspath(os.path.expanduser(value)) if value and os.sep in value else value


ENV_KEY = re.compile(r"^\s+(manager|name|prefix|r|python):\s*[\"']?([^\"'#\s]+)")


def env_block(path):
    """The values under the top-level env: block of lucid-coder.yaml, first of each key (manager, name,
    prefix, r, python). Reads only; {} when the file is unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return {}
    values, in_env = {}, False
    for line in lines:
        if line.strip() and not line.startswith((" ", "\t", "#")):
            in_env = bool(re.match(r"^env:\s*(#.*)?$", line))
        match = in_env and ENV_KEY.match(line)
        if match:
            values.setdefault(match.group(1), match.group(2))
    return values


def env_tools(folder):
    """[(key, path, from prefix?)] for r and python in folder/lucid-coder.yaml: env.r and env.python as
    written, else <prefix>/bin/Rscript and <prefix>/bin/python (the pixi form /lucid-coder:align writes names
    manager, name and prefix only; a pixi env without a prefix lives in .pixi/envs/<name>)."""
    values = env_block(os.path.join(folder, "lucid-coder.yaml"))
    prefix = values.get("prefix") or (".pixi/envs/" + values["name"]
                                      if values.get("manager") == "pixi" and values.get("name") else None)
    found = []
    for key, exe in (("r", "Rscript"), ("python", "python")):
        if key in values:
            found.append((key, os.path.abspath(os.path.join(folder, os.path.expanduser(values[key]))), False))
        elif prefix:
            found.append((key, os.path.abspath(os.path.join(folder, os.path.expanduser(prefix), "bin", exe)), True))
    return found


def env_tool(folder, key, program=None):
    """Path of the env's r or python, when it is a file; with `program`, that program in the same bin/ folder
    (such as scilintr). None when the env names none or the file is missing."""
    for found_key, path, _ in env_tools(folder):
        candidate = os.path.join(os.path.dirname(path), program) if program else path
        if found_key == key and os.path.isfile(candidate):
            return candidate
    return None


def run_tool(command):
    try:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                              errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None


def check_scilintr(path):
    """The Python linter exits 0 on an empty file."""
    with tempfile.TemporaryDirectory() as folder:
        empty = os.path.join(folder, "empty.py")
        open(empty, "w").close()
        done = run_tool([path, empty])
    return done is not None and done.returncode == 0


def r_scilintr_version(path):
    """The installed R package's version through this Rscript, else None."""
    done = run_tool([path, "-e", 'cat(format(packageVersion("scilintr")))'])
    return done.stdout.strip() if done is not None and done.returncode == 0 and \
        done.stdout.strip()[:1].isdigit() else None


def record_tools(root, flags, dry_run):
    """Write the linters that work to .lucid-lab/tools.json, keeping a path already recorded for
    one that does not; say what is missing and how to give its path."""
    path = os.path.join(root, STATE_DIR, "tools.json")
    try:
        with open(path, encoding="utf-8") as handle:
            tools = json.load(handle)
    except (OSError, ValueError):
        tools = {}
    if not isinstance(tools, dict):
        print("note: {} is not a JSON object; rebuilding it from checked tools.".format(path))
        tools = {}
    tools.pop("schema_version", None)  # the marker is not a tool; it is added again when the file is written
    # order: flag, environment variable, the env lucid-coder.yaml names, PATH
    python = find_tool(flags[0] or os.environ.get("LL_SCILINTR") or env_tool(root, "python", program="scilintr"),
                       "LL_SCILINTR", "scilintr")
    rscript = find_tool(flags[1] or os.environ.get("LL_RSCRIPT") or env_tool(root, "r"), "LL_RSCRIPT", "Rscript")
    version = r_scilintr_version(rscript) if rscript else None
    if python and check_scilintr(python):
        tools["scilintr"] = python
    else:
        print("scilintr (Python) not found or not working: {}. Pass --scilintr PATH (such as a venv's "
              "bin/scilintr) or set LL_SCILINTR.".format(python or "no `scilintr` on PATH"))
    if version:
        tools["rscript"], tools["scilintr_r"] = rscript, version
    else:
        print("scilintr (R) not found or not working: {}. Pass --rscript PATH of an Rscript whose R has "
              "scilintr installed (after `module load`, `which Rscript`) or set LL_RSCRIPT.".format(
                  rscript or "no `Rscript` on PATH"))
    if tools:
        tools["schema_version"] = 1  # UD-63; only a file that is written gets it, so no tool still means no file
    if dry_run:
        print("would write {}: {}".format(path, json.dumps(tools)))
        return
    if tools:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(tools, handle, indent=2, sort_keys=True)
            handle.write("\n")
        print("wrote {}: {}".format(path, json.dumps(tools, sort_keys=True)))


def mycelium_version(root):
    """(plugin root, version, name) of the plugin `.mycelium/plugin-root` names:
    (None, None, None) when there is no pointer; (path, None, None) when unreadable. Reads only."""
    pointer = os.path.join(root, ".mycelium", "plugin-root")
    try:
        with open(pointer, encoding="utf-8") as handle:
            plugin = handle.read().strip()
    except OSError:
        return None, None, None
    for manifest in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "plugin.json"):
        try:
            with open(os.path.join(plugin, manifest), encoding="utf-8") as handle:
                data = json.load(handle)
                version = data.get("version")
                name = data.get("name")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(version, str) and version:
            return plugin, version, name
    return plugin, None, None


def mycelium_notice(root):
    """One plain-text line when the Mycelium this repository points at (`.mycelium/plugin-root`, which Mycelium
    writes) is not a version lucid-lab was tested with; nothing when there is no Mycelium here or when integrated
    in lucid-lab. Reads only; never writes Mycelium's files. An unreadable version is said, not assumed fine."""
    plugin, version, name = mycelium_version(root)
    if plugin is None or name == "lucid-lab":
        return None
    tested = ", ".join(TESTED_MYCELIUM)
    if version in TESTED_MYCELIUM:
        return None
    if version:
        return ("note: Mycelium {} is installed here; lucid-lab was tested with {}. Its hook and file "
                "behaviour is unchecked on this version.".format(version, tested))
    return ("note: could not read Mycelium's version from {} (listed by {}); lucid-lab was tested with {}."
            .format(plugin or "an empty path", os.path.join(".mycelium", "plugin-root"), tested))


# ---------------------------------------------------------------- --diagnose (read-only)

def _fallback_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:  # an integer too large for a float
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _fallback_strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _fallback_whole(value, low):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


# gate.json key -> (what the gate accepts, test). Loaded from hooks/config_schema.py when available;
# stdin fallback mirrors it and skills/init/tests/test_gate_init.py fails if the two drift.
_FALLBACK_CONFIG_RULES = {
    "gated_paths": ("a list of strings", _fallback_strings),
    "gated_commands": ("a list of strings", _fallback_strings),
    "approval_hours": ("a number of 0 or more", lambda v: _fallback_number(v) and v >= 0),
    "pin_hash_mb": ("a number of 0 or more", lambda v: _fallback_number(v) and v >= 0),
    "pin_seconds": ("a number of 0 or more", lambda v: _fallback_number(v) and v >= 0),
    "scan_seconds": ("a number of 0 or more (used between 1 and 8)", lambda v: _fallback_number(v) and v >= 0),
    "scan_mtime_filter": ("true or false", lambda v: isinstance(v, bool)),
    "planning_line": ("true or false", lambda v: isinstance(v, bool)),
    "where_mycelium": ("true or false", lambda v: isinstance(v, bool)),
    "pin_scripts": ("true or false", lambda v: isinstance(v, bool)),
    "card_lint": ("true or false", lambda v: isinstance(v, bool)),
    "card_coverage": ("true or false", lambda v: isinstance(v, bool)),
    "focus_notices": ("true or false", lambda v: isinstance(v, bool)),
    "confirm_writes": ("true or false", lambda v: isinstance(v, bool)),
    "lint_on_write": ("true or false", lambda v: isinstance(v, bool)),
    "lint_before_stop": ("true or false", lambda v: isinstance(v, bool)),
    "lint_before_run": ('false, "warn" or "block"', lambda v: v is False or v in ("warn", "block")),
    "loops": ('"off", "warn" or "block"', lambda v: v in ("off", "warn", "block")),
    "companions": ('"off", "warn" or "block"', lambda v: v in ("off", "warn", "block")),
    "on_error": ('"allow" or "deny"', lambda v: v in ("allow", "deny")),
    "dev_packages": ("a list of strings", _fallback_strings),
    "max_runs_per_approval": ("a whole number of 1 or more (or null/unset)", lambda v: v is None or _fallback_whole(v, 1)),
    "checkpoint_steps": ("a whole number of 1 or more, or 0 for off (or null/unset)", lambda v: v is None or _fallback_whole(v, 0)),
    "preset": ('"standard", "strict" or "minimal"', lambda v: v in ("standard", "strict", "minimal")),
}

_number = _config_schema._number if _config_schema is not None else _fallback_number
_strings = _config_schema._strings if _config_schema is not None else _fallback_strings
_whole = _config_schema._whole if _config_schema is not None else _fallback_whole
CONFIG_RULES = _config_schema.CONFIG_RULES if _config_schema is not None else _FALLBACK_CONFIG_RULES


# What the gate does with an invalid value (hooks/gate.py reads each key its own way); keep in step with it.
INVALID_EFFECT = {
    "scan_seconds": "5", "scan_mtime_filter": "off", "planning_line": "on", "where_mycelium": "off",
    "pin_scripts": "pinning is on", "card_lint": "on", "lint_on_write": "on", "card_coverage": "off",
    "focus_notices": "off", "confirm_writes": "off", "lint_before_stop": "off", "lint_before_run": "off", "on_error": "allow",
    "max_runs_per_approval": "no limit", "checkpoint_steps": "off", "loops": "off", "companions": "warn", "dev_packages": "none",
    "preset": "standard",
}
# gated_paths and gated_commands are not type-checked by the gate, so there is no default to fall back to.
UNCHECKED_EFFECT = ("nothing: the gate does not check it, so an int makes the gate error (the run is then "
                    "allowed, or denied if on_error is deny) and a string is read one character at a time")


def last_json_line(path):
    """The last parseable JSON line of a .jsonl file, else None (also when the file is absent)."""
    last = None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    last = json.loads(line)
                except ValueError:
                    continue
    except OSError:
        pass
    return last


def load_json(path):
    """(data, error): the parsed file, or None and a one-line reason."""
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle), None
    except OSError as error:
        return None, error.strerror or str(error)
    except ValueError as error:
        return None, "not valid JSON ({})".format(error)


def default_plugin_root():
    """This plugin's root: $LL_PLUGIN_ROOT, $CLAUDE_PLUGIN_ROOT or $PLUGIN_ROOT, else three folders above
    this script when it runs from a real file (run from stdin, __file__ is '<stdin>' or absent)."""
    for name in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT"):
        if os.environ.get(name):
            return os.environ[name]
    here = globals().get("__file__")
    if isinstance(here, str) and os.path.isfile(here):
        return os.path.abspath(os.path.join(os.path.dirname(here), "..", "..", ".."))
    return None


def hook_commands(events):
    """{event: set of command strings} of a hooks mapping; supports grouped and flat Antigravity entries."""
    found = {}
    if not isinstance(events, dict):
        return found
    for event, groups in events.items():
        if not isinstance(groups, list):
            continue
        commands = set()
        for group in groups:
            if not isinstance(group, dict):
                continue
            if isinstance(group.get("command"), str):
                commands.add(group["command"])
            for hook in group.get("hooks", []):
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    commands.add(hook["command"])
        found[event] = commands
    return found


def diagnose_hooks(plugin, out):
    if not plugin or not os.path.isdir(os.path.join(plugin, "hooks")):
        out.append("hooks: plugin root not found ({}); pass --plugin-root DIR, the folder holding hooks/.".format(
            plugin or "no CLAUDE_PLUGIN_ROOT or PLUGIN_ROOT set, and run from stdin"))
        return
    out.append("hooks (plugin root {}):".format(plugin))
    registered = {}
    for name in ("hooks.json", "codex.json"):
        data, error = load_json(os.path.join(plugin, "hooks", name))
        if error:
            out.append("  {}: unreadable: {}".format(name, error))
            registered[name] = None
            continue
        registered[name] = hook_commands(data.get("hooks") if isinstance(data, dict) else None)
        out.append("  {}: {} events registered: {}".format(
            name, len(registered[name]), ", ".join(sorted(registered[name])) or "none"))
    root_hooks = os.path.join(plugin, "hooks.json")
    if os.path.isfile(root_hooks):
        data, error = load_json(root_hooks)
        if error:
            out.append("  ./hooks.json: unreadable: {}".format(error))
        elif isinstance(data, dict):
            events = {}
            for spec in data.values():
                if isinstance(spec, dict):
                    events.update({k: v for k, v in spec.items() if k != "enabled"})
            parsed = hook_commands(events)
            out.append("  ./hooks.json: {} events registered: {}".format(
                len(parsed), ", ".join(sorted(parsed)) or "none"))
    oc_index = os.path.join(plugin, "opencode", "index.js")
    if not os.path.isfile(oc_index):
        out.append("  opencode/index.js: PROBLEM missing")
    else:
        try:
            with open(oc_index, encoding="utf-8", errors="replace") as handle:
                oc_text = handle.read()
        except OSError as exc:
            out.append("  opencode/index.js: PROBLEM unreadable: {}".format(exc.strerror or exc))
        else:
            has_all = '"--all"' in oc_text or "'--all'" in oc_text
            if has_all:
                out.append("  opencode/index.js: present (--all wired)")
            else:
                out.append("  opencode/index.js: PROBLEM present, but --all is not wired")
    oc_pkg = os.path.join(plugin, "opencode", "package.json")
    if not os.path.isfile(oc_pkg):
        out.append("  opencode/package.json: PROBLEM missing")
    else:
        pkg_data, pkg_err = load_json(oc_pkg)
        if pkg_err or not isinstance(pkg_data, dict):
            out.append("  opencode/package.json: PROBLEM unreadable: {}".format(pkg_err or "expected a JSON object"))
        else:
            out.append("  opencode/package.json: {} {}".format(
                pkg_data.get("name", "unknown"), pkg_data.get("version", "unknown")))


def _vendor_family(model_name):
    if not isinstance(model_name, str) or not model_name.strip():
        return None
    low = model_name.strip().lower()
    if any(tok in low for tok in ("gemini", "neon", "helium", "carbon", "hydrogen", "argon", "flash")):
        return "google"
    if any(tok in low for tok in ("claude", "opus", "sonnet", "haiku")):
        return "anthropic"
    if any(tok in low for tok in ("gpt", "codex", "openai", "fable")) or re.match(r"^o[134](?:\b|-)", low):
        return "openai"
    return None


def _resolve_parent_model_readonly(state, raw_harness):
    if isinstance(raw_harness, dict) and isinstance(raw_harness.get("parent_model"), str) and raw_harness["parent_model"].strip():
        return raw_harness["parent_model"].strip(), "harness.json"
    for key in PARENT_MODEL_ENVS:
        val = os.environ.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip(), "env:" + key
    mpath = os.path.join(state, "models.json")
    if os.path.isfile(mpath) and not os.path.islink(mpath):
        mdata, merr = load_json(mpath)
        if not merr and isinstance(mdata, dict):
            dm = mdata.get("default_model")
            if isinstance(dm, str) and dm.strip():
                return dm.strip(), "models.json"
    return None, None


def _diagnose_mode_state(state, out):
    out.append("mode state:")
    mode_dir = os.path.join(state, "mode")
    repo_file = os.path.join(mode_dir, "repo.json")
    if os.path.isfile(repo_file):
        rdata, rerr = load_json(repo_file)
        if rerr or not isinstance(rdata, dict) or rdata.get("mode") not in ("mindful", "explore"):
            out.append("  mode/repo.json: PROBLEM corrupt/invalid ({}); fails closed to mindful.".format(
                rerr or "invalid mode record"))
        else:
            extra = ", episode={}".format(rdata["episode_id"]) if rdata.get("episode_id") else ""
            out.append("  mode/repo.json: mode={} (safety_floor={}{})".format(
                rdata["mode"], rdata.get("safety_floor", "standard"), extra))
    else:
        out.append("  mode/repo.json: none (default mindful)")

    valid_sessions = 0
    explore_sessions = 0
    corrupt_sessions = []
    if os.path.isdir(mode_dir):
        try:
            names = sorted(os.listdir(mode_dir))
        except OSError:
            names = []
        for fname in names:
            if not fname.endswith(".json") or fname == "repo.json":
                continue
            sdata, serr = load_json(os.path.join(mode_dir, fname))
            if serr or not isinstance(sdata, dict) or sdata.get("mode") not in ("mindful", "explore"):
                corrupt_sessions.append((fname, serr or "invalid mode record"))
            else:
                valid_sessions += 1
                if sdata["mode"] == "explore":
                    explore_sessions += 1
    out.append("  mode/<sid>.json: {} active session file(s) ({} explore, {} mindful)".format(
        valid_sessions, explore_sessions, valid_sessions - explore_sessions))
    for fname, serr in corrupt_sessions:
        out.append("  PROBLEM mode/{}: corrupt JSON ({}); fails closed to mindful.".format(fname, serr))

    off_file = os.path.join(state, "off.json")
    if os.path.isfile(off_file):
        out.append("  off.json: present (legacy repo-wide gate off; `mode explore --repo` is the dual-mode equivalent)")
    else:
        out.append("  off.json: absent")

    grants_dir = os.path.join(state, "explore-grants")
    if os.path.isdir(grants_dir):
        try:
            grant_count = sum(1 for n in os.listdir(grants_dir) if n.endswith(".json"))
        except OSError:
            grant_count = 0
        out.append("  explore-grants/: {} legacy session grant file(s)".format(grant_count))
    else:
        out.append("  explore-grants/: absent")


def _diagnose_harness(state, out):
    hpath = os.path.join(state, "harness.json")
    if not os.path.isfile(hpath):
        out.append("harness: none ({}/harness.json absent; defaults: autonomy=default, enforcement=enforce, write_scope=off).".format(
            STATE_DIR))
        return
    raw, err = load_json(hpath)
    if err or not isinstance(raw, dict):
        out.append("harness: PROBLEM {}/harness.json unreadable: {}.".format(STATE_DIR, err or "expected a JSON object"))
        return

    problems = []
    known_top = {"schema", "schema_version", "autonomy", "profile", "enforcement",
                 "parent_model", "write_scope", "spawns", "breakpoints"}
    if "schema" in raw and raw["schema"] != HARNESS_SCHEMA:
        problems.append("invalid schema {!r}; expected {!r}".format(raw["schema"], HARNESS_SCHEMA))
    if "schema_version" in raw and (isinstance(raw["schema_version"], bool) or raw["schema_version"] != 1):
        problems.append("invalid schema_version {!r}; expected 1".format(raw["schema_version"]))
    for key in sorted(set(raw) - known_top):
        problems.append("unknown key {!r}".format(key))
    if "profile" in raw:
        problems.append(
            'deprecated key "profile" present; migrate to "autonomy" (default|supervised|airlock) '
            'via typed `mode harness <level>`'
        )

    if "autonomy" in raw and raw.get("autonomy") is not None:
        raw_level, level_key = raw.get("autonomy"), "autonomy"
    elif "profile" in raw and raw.get("profile") is not None:
        raw_level, level_key = raw.get("profile"), "profile"
    else:
        raw_level, level_key = "default", "autonomy"
    level = HARNESS_ALIASES.get(raw_level, raw_level) if isinstance(raw_level, str) else None
    if level not in HARNESS_VALID_AUTONOMY:
        problems.append("invalid {} {!r}".format(level_key, raw_level))
        level = "default"

    eff = build_harness_doc(level, "enforce")
    raw_enf = raw.get("enforcement")
    if raw_enf is not None:
        if raw_enf in HARNESS_VALID_ENFORCEMENTS:
            eff["enforcement"] = raw_enf
        else:
            problems.append("invalid enforcement {!r}".format(raw_enf))

    ws = raw.get("write_scope")
    if isinstance(ws, dict):
        for k in sorted(set(ws) - {"mode", "allow_globs", "deny_globs"}):
            problems.append("unknown write_scope key {!r}".format(k))
        if ws.get("mode") in HARNESS_VALID_WRITE_MODES:
            eff["write_scope"]["mode"] = ws["mode"]
        elif ws.get("mode") is not None:
            problems.append("invalid write_scope.mode {!r}".format(ws.get("mode")))
        for k in ("allow_globs", "deny_globs"):
            if k in ws:
                if _strings(ws[k]):
                    eff["write_scope"][k] = list(ws[k])
                else:
                    problems.append("write_scope.{} must be a list of strings".format(k))
    elif ws is not None:
        problems.append("write_scope must be an object")

    sp = raw.get("spawns")
    if isinstance(sp, dict):
        known_sp = {"max_workers_per_turn", "max_total_spawns", "max_depth",
                    "inject_preamble", "worker_rules_file", "require_cross_vendor_judge"}
        for k in sorted(set(sp) - known_sp):
            problems.append("unknown spawns key {!r}".format(k))
        for k in ("max_workers_per_turn", "max_total_spawns", "max_depth"):
            if k in sp:
                val = sp[k]
                if val is None or _whole(val, 0):
                    eff["spawns"][k] = val
                else:
                    problems.append("invalid spawns.{}".format(k))
        for k in ("inject_preamble", "require_cross_vendor_judge"):
            if k in sp:
                if isinstance(sp[k], bool):
                    eff["spawns"][k] = sp[k]
                else:
                    problems.append("spawns.{} must be boolean".format(k))
        if "worker_rules_file" in sp and sp["worker_rules_file"] is not None:
            if isinstance(sp["worker_rules_file"], str) and sp["worker_rules_file"].strip():
                eff["spawns"]["worker_rules_file"] = sp["worker_rules_file"].strip()
            else:
                problems.append("spawns.worker_rules_file must be a non-empty string or null")
    elif sp is not None:
        problems.append("spawns must be an object")

    bp = raw.get("breakpoints")
    if isinstance(bp, dict):
        if "between_steps" in bp and not _strings(bp["between_steps"]):
            problems.append("breakpoints.between_steps must be a list of strings")
    elif bp is not None:
        problems.append("breakpoints must be an object")

    eff_sp = eff["spawns"]
    out.append("harness ({}/harness.json):".format(STATE_DIR))
    out.append(
        "  effective: autonomy={} · enforcement={} · write_scope={} · "
        "spawns(max_per_turn={}, max_total={}, max_depth={}, inject_preamble={}, cross_vendor_judge={})".format(
            eff["autonomy"],
            eff["enforcement"],
            eff["write_scope"]["mode"],
            eff_sp["max_workers_per_turn"] if eff_sp["max_workers_per_turn"] is not None else "unlimited",
            eff_sp["max_total_spawns"] if eff_sp["max_total_spawns"] is not None else "unlimited",
            eff_sp["max_depth"] if eff_sp["max_depth"] is not None else "unlimited",
            "on" if eff_sp["inject_preamble"] else "off",
            "on" if eff_sp["require_cross_vendor_judge"] else "off",
        )
    )
    parent_model, parent_src = _resolve_parent_model_readonly(state, raw)
    if eff_sp["require_cross_vendor_judge"] and not _vendor_family(parent_model):
        problems.append(
            "require_cross_vendor_judge=true with unresolved parent_model ({}); "
            "set parent_model in .lucid-lab/harness.json or LL_PARENT_MODEL".format(parent_model or "none")
        )
    elif parent_model and parent_src:
        out.append("  parent_model: {} ({})".format(parent_model, parent_src))
    for note in problems:
        out.append("  PROBLEM harness.json: {}.".format(note))


def _diagnose_models(state, out):
    mpath = os.path.join(state, "models.json")
    if not os.path.isfile(mpath):
        out.append("models: none ({}/models.json absent; defaults: default_tier=inherit, auto_route_swarm=off).".format(
            STATE_DIR))
        return
    raw, err = load_json(mpath)
    if err or not isinstance(raw, dict):
        out.append("models: PROBLEM {}/models.json unreadable: {}.".format(STATE_DIR, err or "expected a JSON object"))
        return

    problems = []
    if "schema" in raw and raw["schema"] != MODELS_SCHEMA:
        problems.append("invalid schema {!r}; expected {!r}".format(raw["schema"], MODELS_SCHEMA))
    if "schema_version" in raw and (isinstance(raw["schema_version"], bool) or raw["schema_version"] != 1):
        problems.append("invalid schema_version {!r}; expected 1".format(raw["schema_version"]))

    default_tier = "inherit"
    if "default_tier" in raw and raw["default_tier"] is not None:
        if raw["default_tier"] in MODELS_VALID_TIERS:
            default_tier = raw["default_tier"]
        else:
            problems.append("invalid default_tier {!r}".format(raw["default_tier"]))

    auto_route = False
    if "auto_route_swarm" in raw and raw["auto_route_swarm"] is not None:
        if isinstance(raw["auto_route_swarm"], bool):
            auto_route = raw["auto_route_swarm"]
        else:
            problems.append("auto_route_swarm must be a boolean")

    configured_tiers = []
    raw_tiers = raw.get("tiers")
    if isinstance(raw_tiers, dict):
        for tier, entry in sorted(raw_tiers.items()):
            if tier not in MODELS_VALID_TIERS:
                problems.append("unknown tier {!r}".format(tier))
                continue
            if entry is None:
                continue
            if not isinstance(entry, dict):
                problems.append("tiers.{} must be an object".format(tier))
                continue
            mapped = entry.get("swarm_model")
            if mapped is None:
                continue
            if isinstance(mapped, str) and mapped.strip():
                configured_tiers.append("{}={}".format(tier, mapped.strip()))
            else:
                problems.append("tiers.{}.swarm_model must be a non-empty string or null".format(tier))
    elif raw_tiers is not None:
        problems.append("tiers must be an object")

    for section in ("roles", "workflows"):
        raw_map = raw.get(section)
        if raw_map is None:
            continue
        if not isinstance(raw_map, dict):
            problems.append("{} must be an object".format(section))
            continue
        for key, value in sorted(raw_map.items()):
            if value not in MODELS_VALID_TIERS:
                problems.append("invalid tier {!r} for {}.{}".format(value, section, key))

    out.append(
        "models ({}/models.json): default_tier={} · auto_route_swarm={} · tiers={}".format(
            STATE_DIR,
            default_tier,
            "on" if auto_route else "off",
            ", ".join(configured_tiers) if configured_tiers else "none pinned",
        )
    )
    for note in problems:
        out.append("  PROBLEM models.json: {}.".format(note))


def old_plugin_lines(plugin_root):
    """`ll migrate`'s warning for each pre-rename plugin still enabled; [] when it cannot be told."""
    if not plugin_root:
        return []
    try:
        sys.path.append(os.path.join(plugin_root, "skills", "init", "scripts"))
        sys.dont_write_bytecode = True  # --diagnose writes nothing
        import migrate

        return ["PROBLEM " + note for note in migrate._old_plugin_warnings()]
    except Exception:
        return []


def diagnose(root, plugin_root):
    """The read-only report, as a list of lines. Nothing here writes a file or creates a folder."""
    out = ["lucid-lab diagnose (read-only; nothing was written)", "repository: " + root]
    gated = gated_ancestor(root)
    state = os.path.join(gated or root, STATE_DIR)
    if gated is None:
        out.append("gate: off here (no {}/gate.json from {} upward); effective config would be the defaults.".format(
            STATE_DIR, root))
        saved = {}
    else:
        saved, error = load_json(os.path.join(state, "gate.json"))
        out.append("gate: on, from {}/gate.json".format(os.path.join(gated, STATE_DIR)))
        if error or not isinstance(saved, dict):
            out.append("  gate.json unreadable: {}; the gate reads it as broken.".format(
                error or "expected a JSON object"))
            saved = {}
    config = effective_config(saved)
    out.append("effective config (defaults merged with gate.json):")
    for key in sorted(config):
        out.append("  {}: {}{}".format(key, json.dumps(config[key]), "" if key in saved else "  (default)"))
    out.append("  null means no run limit for max_runs_per_approval and no checkpoint for checkpoint_steps; "
               "checkpoint_steps: 0 also turns checkpoints off.")
    for key in sorted(saved):
        rule = CONFIG_RULES.get(key)
        if key == "step_format":  # read by new-analysis, not by the gate
            out.append("  step_format: {} (new-analysis default step format; the gate ignores it).".format(
                json.dumps(saved[key])))
            continue
        if rule is None:
            out.append("  PROBLEM {}: not a key this gate reads (typo?); ignored.".format(key))
        elif not rule[1](saved[key]):
            effect = (UNCHECKED_EFFECT if key in ("gated_paths", "gated_commands") else
                      INVALID_EFFECT.get(key, "the default"))
            out.append("  PROBLEM {}: {} is invalid; the gate wants {}, and uses {}.".format(
                key, json.dumps(saved[key]), rule[0], effect))
    diagnose_hooks(plugin_root, out)
    _diagnose_mode_state(state, out)
    _diagnose_harness(state, out)
    _diagnose_models(state, out)
    out += old_plugin_lines(plugin_root)
    plugin, version, pkg_name = mycelium_version(gated or root)
    if plugin is None:
        out.append("mycelium: none found here (no .mycelium/plugin-root); lucid-lab works without it.")
    elif pkg_name == "lucid-lab" and version:
        out.append("mycelium: integrated in lucid-lab {} ({}).".format(version, plugin))
    elif version:
        out.append("mycelium: {} at {} ({}).".format(
            version, plugin, "tested" if version in TESTED_MYCELIUM else
            "not one of the tested versions " + ", ".join(TESTED_MYCELIUM)))
    else:
        out.append("mycelium: version unreadable at {} (listed by .mycelium/plugin-root).".format(plugin))
    env_file = os.path.join(gated or root, "lucid-coder.yaml")  # lucid-coder's env pointer, read by new-analysis
    if not os.path.isfile(env_file):
        out.append("environment: no lucid-coder.yaml; new-analysis uses Rscript and python from PATH "
                   "(/lucid-coder:align writes one).")
    else:
        named = []
        for key, path, derived in env_tools(gated or root):
            if not derived:
                named.append("{} {} ({})".format(key, path, "found" if os.path.isfile(path) else "PROBLEM: not a file"))
            elif os.path.isfile(path):
                named.append("{} {} (found, from the prefix)".format(key, path))
            else:
                named.append("{} not found at {} (from the prefix; new-analysis keeps the name on PATH)".format(key, path))
        out.append("environment: {}: {}.".format(env_file, "; ".join(named) or "PROBLEM: names no r or python, "
                                                 "and no prefix or pixi env name to find them in"))
    recorded = load_json(os.path.join(state, "tools.json"))[0]
    recorded = recorded if isinstance(recorded, dict) else {}
    out.append("optional readers and linters (presence only; nothing is run):")
    out.append("  h5py: {}".format("importable" if importlib.util.find_spec("h5py") else "not importable"))
    for name in ("scilintr", "Rscript", "sacct"):
        path = shutil.which(name)
        out.append("  {}: {}".format(name, path or "not on PATH"))
    if recorded:
        out.append("  recorded by `--tools` in tools.json: " + json.dumps(recorded, sort_keys=True))
    comp_coder, comp_writer = None, None
    if plugin_root:
        for attr, mod_name in (("comp_coder", "lucid_coder"), ("comp_writer", "lucid_writer")):
            mod_path = os.path.join(plugin_root, "skills", "report", "scripts", mod_name + ".py")
            if os.path.isfile(mod_path):
                try:
                    spec = importlib.util.spec_from_file_location("gate_init_" + mod_name, mod_path)
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    found_path = mod.root()
                    if attr == "comp_coder":
                        comp_coder = found_path
                    else:
                        comp_writer = found_path
                except Exception:
                    pass
    out.append("companions: lucid-coder {}; lucid-writer {}.".format(
        comp_coder or "not found", comp_writer or "not found"))
    out.append("last observed:")
    receipt = last_json_line(os.path.join(state, "receipts.jsonl"))
    if isinstance(receipt, dict):
        out.append("  newest receipt: host {}; exit_status {}; kind {}.".format(
            receipt.get("host") or "not recorded (Claude Code, or a receipt from before hosts were recorded)",
            "present: " + json.dumps(receipt["exit_status"]) if "exit_status" in receipt else "absent",
            receipt.get("kind", "unknown")))
    else:
        out.append("  no run receipt recorded yet.")
    error = last_json_line(os.path.join(state, "gate-errors.jsonl"))
    if isinstance(error, dict):
        out.append("  last gate error: {} hook, decision {}: {}".format(
            error.get("event", "unknown"), error.get("decision", "unknown"), error.get("error", "")))
    else:
        out.append("  no gate error recorded.")
    out.append("note: a hook registered in a manifest, or a gate.json in the repository, does not prove the host "
               "has enabled or trusted the hooks. Check /hooks in Codex or Claude Code, or `agy plugin list` in "
               "Antigravity, and restart the session.")
    return out


def main(argv):
    parser = argparse.ArgumentParser(prog="gate_init")
    parser.add_argument("--root", "--repo", dest="root", default=None, help="repository to gate (default: git toplevel of cwd)")
    parser.add_argument("--paths", nargs="+", help="gated_paths globs (default: analysis/** nbs/**)")
    parser.add_argument("--commands", nargs="+", help="gated_commands (default: sbatch snakemake nextflow)")
    parser.add_argument("--hours", type=float, help="approval_hours (default: 24)")
    parser.add_argument("--preset", choices=["standard", "strict", "minimal"],
                        help="config preset to write to gate.json (default: standard)")
    parser.add_argument("--harness", choices=["default", "supervised", "airlock", "standard"],
                        help="create .lucid-lab/harness.json if absent (normalizes standard -> default)")
    parser.add_argument("--enforcement", choices=["enforce", "shadow"],
                        help="--harness: enforcement mode (enforce or shadow; requires --harness)")
    parser.add_argument("--tools", action="store_true",
                        help="also record where scilintr (Python) and Rscript with scilintr are, in tools.json")
    parser.add_argument("--scilintr", help="--tools: path of the Python scilintr (default: $LL_SCILINTR, else PATH)")
    parser.add_argument("--rscript", help="--tools: path of an Rscript whose R has scilintr (default: $LL_RSCRIPT, else PATH)")
    parser.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    parser.add_argument("--diagnose", action="store_true",
                        help="read-only report: effective config, hooks, mode, harness, models, Mycelium, tools, last receipt and gate error")
    parser.add_argument("--plugin-root", default=None,
                        help="--diagnose: this plugin's folder (default: $LL_PLUGIN_ROOT, $CLAUDE_PLUGIN_ROOT, $PLUGIN_ROOT, or beside the script)")
    args = parser.parse_args(argv)
    if args.diagnose and (args.paths or args.commands or args.hours is not None or args.preset or args.harness
                          or args.enforcement or args.tools or args.scilintr or args.rscript or args.dry_run):
        parser.error("--diagnose only reports; do not combine it with options that change or record anything")
    if args.enforcement and not args.harness:
        parser.error("--enforcement requires --harness")
    if args.plugin_root and not args.diagnose:
        parser.error("--plugin-root only applies to --diagnose")
    if args.hours is not None and (not math.isfinite(args.hours) or args.hours < 0):
        parser.error("--hours must be finite and 0 or more")

    root = os.path.abspath(args.root) if args.root else repo_root(os.getcwd())
    if args.diagnose:
        print("\n".join(diagnose(root, os.path.abspath(args.plugin_root) if args.plugin_root
                                  else default_plugin_root())))
        return 0
    existing = gated_ancestor(root)
    if existing:
        try:
            with open(os.path.join(existing, STATE_DIR, "gate.json"), encoding="utf-8") as handle:
                saved = json.load(handle)
            if not isinstance(saved, dict):
                raise ValueError("expected a JSON object")
            config = effective_config(saved)
        except (OSError, ValueError) as error:
            print("already gated: {} (gate.json unreadable: {})".format(existing, error))
            return 1
        print("already gated: {}".format(existing))
        print("effective config: " + json.dumps(config, sort_keys=True))
        print("no changes made to gate.json; edit {}/gate.json by hand to change it.".format(
            os.path.join(existing, STATE_DIR)))
        if args.tools:
            record_tools(existing, (args.scilintr, args.rscript), args.dry_run)
        if args.harness:
            write_harness(existing, args.harness, args.enforcement, args.dry_run)
        notice = mycelium_notice(existing)
        if notice:
            print(notice)
        return 0

    config = {}
    if args.preset:
        config["preset"] = args.preset
    if args.paths:
        config["gated_paths"] = args.paths
    if args.commands:
        config["gated_commands"] = args.commands
    if args.hours is not None:
        config["approval_hours"] = int(args.hours) if args.hours == int(args.hours) else args.hours
    effective = effective_config(config)
    ignored = is_ignored(root)
    verb = "would create" if args.dry_run else "created"

    if not args.dry_run:
        try:
            os.makedirs(os.path.join(root, STATE_DIR), exist_ok=True)
            with open(os.path.join(root, STATE_DIR, "gate.json"), "w", encoding="utf-8") as handle:
                json.dump(config, handle, indent=2)
                handle.write("\n")
        except OSError as error:
            print("cannot create {}/gate.json: {}".format(os.path.join(root, STATE_DIR), error.strerror or error))
            return 1
        if not ignored:
            add_ignore(root)

    print("{} {}/gate.json: {}".format(verb, os.path.join(root, STATE_DIR), json.dumps(config)))
    if ignored:
        print(".gitignore: {} already ignored".format(IGNORE_LINE))
    else:
        print(".gitignore: {} {}".format("would add" if args.dry_run else "added", IGNORE_LINE))
    print("effective config: " + json.dumps(effective, sort_keys=True))
    missing = missing_paths(root, effective["gated_paths"])
    if len(missing) == len(effective["gated_paths"]):
        print("WARNING: none of gated_paths exist here ({}); only gated_commands will be "
              "blocked until they do.".format(", ".join(missing)))
    elif missing:
        print("note: not present yet: " + ", ".join(missing))
    bare = bare_folders(root, effective["gated_paths"])
    if bare:
        print("WARNING: gated_paths without a glob match only the folder itself, not the files in it ({}); "
              "write e.g. {}/** to cover them.".format(", ".join(repr(p) for p in bare), (bare[0] or ".").rstrip("/")))
    if args.tools:
        record_tools(root, (args.scilintr, args.rscript), args.dry_run)
    if args.harness:
        write_harness(root, args.harness, args.enforcement, args.dry_run)
    notice = mycelium_notice(root)
    if notice:
        print(notice)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
