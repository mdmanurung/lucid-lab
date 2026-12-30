"""Scaffold a new analysis folder that plugs into Mycelium.

Run from stdin so Mycelium's hooks stay closed, with every option in --flag=value form
(the approval gate reads a bare analysis/... argument as a script to run):
    <plugin>/hooks/llpy - --dest=analysis/<name> [--steps=01_a.R,02_b.py,03_c.ipynb,04_d.qmd,05_e.marimo.py]
              [--format=R|py|ipynb|qmd|marimo] [--lang=r|python]
              [--data=PATH ...] [--code=PATH ...] [--doc-template=PATH] [--panels=Fig1a.R,Fig1b.py]
              [--wrapper=NN_name:skill-name ...]
              --templates=<skill-dir>/templates [--dry-run] < new_analysis.py

Creates <dest>/ with numbered step stubs in code/, a Snakefile that runs them in
order, run.sh, run.sbatch, the analysis doc (Mycelium's analysis-readme template: <NAME>.md in a
Mycelium repository, README.md elsewhere), and data/ code/ plans/ outputs/ logs/ reports/
(plans/ holds PLAN.md and TRACKER.md; reports/ holds <name>.qmd, a Quarto report skeleton with a
mermaid chain of the steps and one Methods and Results tab per step, for the report skill to fill). data/ holds symlinks, and code/ holds the steps plus any
linked shared code. Refuses a non-empty <dest>, never
overwrites, and writes nothing outside <dest> except an empty lock file, .<name>.scaffold.lock, that it
leaves in the parent folder. Stdlib-only; runs on Python 3.12+.

--wrapper=NN_name:skill-name adds code/NN_name.sh, a stub that runs a pipeline skill's script from inside the
repository (the gate ignores scripts outside it), with a plan row and a tracker row; it is not in the Snakefile.
The theme files take a theme_set(...) call from an active lucid-coder fig.theme rule when there is one.

--panels adds a manuscript layer: one code/plot_<panel> stub per panel, config/figure_map.tsv and
config/manuscript_checks.json for verify manuscript, with repository-relative paths. On a non-empty
<dest> it adds only the manuscript files that are missing and never overwrites one that exists.

--migrate moves a run-folder analysis (a Snakefile with RUN/OUT/BASE and outputs/run_*/ folders) to the
step-folder layout. It writes Snakefile.new, run.sh.new, run.sbatch.new, _quarto.yml.new and MIGRATE.md next to the
originals and prints the Snakefile diff; --apply renames the originals to *.pre-0.27 and installs the new files;
--seed step=run copies a step's declared outputs out of a run folder. It never edits code/ or deletes a run folder.
"""

import argparse
import contextlib
import datetime
import difflib
import fcntl
import json
import os
import re
import subprocess
import shutil
import tempfile
import sys

ap = None  # hooks/analysis_paths.py, loaded by load_paths from --templates
lucid_coder_root = None  # report/scripts/lucid_coder.root, loaded by load_paths


def load_paths(templates):
    """Import the shared resolver. This script runs from stdin, so it finds hooks/ from --templates
    (<plugin>/skills/new-analysis/templates)."""
    global ap
    hooks = os.path.join(os.path.abspath(templates), "..", "..", "..", "hooks")
    sys.dont_write_bytecode = True
    if hooks not in sys.path:
        sys.path.insert(0, hooks)
    import analysis_paths
    ap = analysis_paths
    reports = os.path.join(os.path.abspath(templates), "..", "..", "report", "scripts")
    if reports not in sys.path:
        sys.path.insert(0, reports)
    import lucid_coder
    global lucid_coder_root
    lucid_coder_root = lucid_coder.root


PANEL = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)\.(R|py)$")
STEP = re.compile(r"^(\d{2})_([A-Za-z0-9][A-Za-z0-9_-]*)(?:\.(R|py|ipynb|qmd|marimo\.py))?$")
FORMATS = ("R", "py", "ipynb", "qmd", "marimo")
EXT = {"marimo": "marimo.py"}  # the file suffix of a format, where it differs from its name
DEFAULT_STEPS = "01_prepare.R,02_fit.R,03_show.R"
DEFAULT_NAMES = ("01_prepare", "02_fit", "03_show")  # --format gives these one extension
STATE_DIR = ".lucid-lab"  # holds gate.json, whose "step_format" is the repository default
LANGS = {"r": "R", "python": "py"}  # --lang for a qmd step: knitr (R) or jupyter (Python)
DIRS = ["data", "code", "plans", "outputs", "logs", "reports"]
UNTRACKED_OK = {"outputs/", "logs/"}  # often ignored on purpose (large or regenerable files)
OUTPUT_EXT = {"R": ".rds", "py": ".parquet"}
MYCELIUM_TEMPLATE = os.path.join("skills", "core", "templates", "analysis-readme.md")
SHOW = re.compile(r"_show$")  # a script step named NN_show is the figure step: it writes figures/ and source_data/
THEMES = ("report.scss", "report-dark.scss")  # Quarto theme from DESIGN.md, copied under reports/
MYCELIUM_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CODE_THEMES = ("theme.R", "theme.py")  # the shared plot style, written to code/
FINDINGS_HINT = ("<!-- One bullet per result: the claim, its .living/findings ID once crystallized, "
                 "and a link to its saved, inspected plot and panel. Plots are the primary interpretive outputs; "
                 "use a table only as an explicit fallback with a reason a plot cannot convey the evidence. "
                 "End with a tag naming the outputs/ file behind it: [agent-derived: `outputs/<file>`]. -->")


class Refusal(Exception):
    pass


def git(cwd, *args):
    try:
        return subprocess.run(["git", "-C", cwd] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except OSError:
        return None


def canonical(path):
    """Absolute path with symlinked parents resolved, keeping the last component as named."""
    path = os.path.abspath(path)
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def inside(path, root):
    return root is not None and (path == root or path.startswith(root.rstrip(os.sep) + os.sep))


def display(path, root):
    return os.path.relpath(path, root) if inside(path, root) else path


def parse_steps(text, fmt, lang):
    steps, previous = [], -1
    for name in [part.strip() for part in text.split(",") if part.strip()]:
        match = STEP.match(name)
        kind = match and ("marimo" if match.group(3) == "marimo.py" else match.group(3) or fmt)
        if not kind:
            raise Refusal("step {!r} must look like NN_name.R, NN_name.py, NN_name.ipynb, NN_name.qmd or NN_name.marimo.py "
                          "(or NN_name with --format)".format(name))
        name = "{}.{}".format(match.group(0), EXT.get(kind, kind)) if not match.group(3) else name
        number = int(match.group(1))
        if number <= previous:
            raise Refusal("step numbers must increase: {} comes after {:02d}".format(name, previous))
        previous = number
        stem = "{}_{}".format(match.group(1), match.group(2))
        step_lang = lang if kind == "qmd" else "r" if kind == "R" else "python"
        show = kind in ("R", "py") and bool(SHOW.search(stem))
        steps.append({"file": name, "path": "code/" + name, "num": match.group(1), "stem": stem, "kind": kind,
                      "lang": step_lang, "rule": "step" + re.sub(r"\W", "_", stem), "show": show,
                      "dir": "outputs/" + stem,  # the step's own folder; a rerun overwrites it
                      "html": "outputs/{0}/{0}.html".format(stem) if kind == "qmd" else None,
                      "executed": name if kind == "ipynb" else None,
                      "stub": "stub_{}.qmd".format(step_lang) if kind == "qmd" else
                      "stub_marimo.py" if kind == "marimo" else "stub_show." + kind if show else "stub." + kind})
    if not steps:
        raise Refusal("--steps is empty")
    for step, after in zip(steps, steps[1:] + [None]):  # a table both languages read when the next step differs
        ext = ".tsv" if after and after["lang"] != step["lang"] else OUTPUT_EXT[LANGS[step["lang"]]]
        if step["show"]:  # figures and their plotted table share the step's stem (layout contract, rule 3)
            step["outs"] = ["figures/{}.png".format(step["stem"]), "figures/{}.pdf".format(step["stem"]),
                            "source_data/{}.tsv".format(step["stem"])]
            step["rel_out"] = step["outs"][-1]
        else:
            step["rel_out"] = step["stem"] + ext
            step["outs"] = [step["rel_out"]]
        step["output"] = "{}/{}".format(step["dir"], step["rel_out"])  # outputs/<stem>/..., for docs and stubs
    for before, step in zip([None] + steps, steps):
        step["rel_in"] = before["rel_out"] if before else None
        step["input"] = before["output"] if before else None
        step["in_stem"] = before["stem"] if before else None
    return steps


ENV_FILE = "lucid-coder.yaml"  # lucid-coder's env pointer: env.r and env.python, or env.prefix, name the interpreters
# ponytail: line match on lucid-coder's flat env block, no YAML parser; parse properly if the file grows nested r:/python: keys
ENV_LINE = re.compile(r"^\s+(manager|name|prefix|r|python):\s*[\"']?([^\"'#\s]+)")
ENV_HEAD = re.compile(r"^env:\s*(#.*)?$")


def interpreters(root):
    """Rscript, python and jupyter from lucid-coder.yaml at the root, each kept only when the file exists;
    bare names otherwise. env.r and env.python win; without them (the pixi form /lucid-coder:align writes:
    manager, name, prefix) the interpreters are <prefix>/bin/Rscript and <prefix>/bin/python.
    Returns (paths, used, note)."""
    found = {"rscript": "Rscript", "python": "python", "jupyter": "jupyter"}
    path = os.path.join(root, ENV_FILE) if root else None
    if not path or not os.path.isfile(path):
        return found, [], "environment: none recorded; run /lucid-coder:align to write lucid-coder.yaml"
    try:
        lines = ap.read(path, "strict").splitlines()
    except (OSError, ValueError):  # unreadable or not UTF-8
        return found, [], "environment: WARNING: {} could not be read; kept the bare names on PATH".format(ENV_FILE)
    values, in_env = {}, False
    for line in lines:  # only the top-level env: block counts
        if line.strip() and not line.startswith((" ", "\t", "#")):
            in_env = bool(ENV_HEAD.match(line))
        match = in_env and ENV_LINE.match(line)
        if match:
            values.setdefault(match.group(1), match.group(2))
    named = {tool: os.path.abspath(os.path.join(root, os.path.expanduser(values[key])))
             for key, tool in (("r", "rscript"), ("python", "python")) if key in values}
    prefix = values.get("prefix") or (".pixi/envs/" + values["name"]
                                      if values.get("manager") == "pixi" and values.get("name") else None)
    derived = {}  # from the prefix: kept only when the file exists, so a python-only env raises no warning
    if prefix:
        bindir = os.path.abspath(os.path.join(root, os.path.expanduser(prefix), "bin"))
        derived = {tool: os.path.join(bindir, exe) for tool, exe in (("rscript", "Rscript"), ("python", "python"))
                   if tool not in named}
    chosen = dict(derived, **named)
    if "python" in chosen:
        chosen["jupyter"] = os.path.join(os.path.dirname(chosen["python"]), "jupyter")
    used = sorted(k for k, v in chosen.items() if os.path.isfile(v))
    missing = sorted(k for k in named if k not in used)
    found.update({k: chosen[k] for k in used})
    note = "environment: {} from {}".format(", ".join(used) or "nothing", ENV_FILE)
    if any(k in derived for k in used):
        note += " (from the prefix: " + ", ".join(sorted(k for k in used if k in derived)) + ")"
    if missing:
        note += "; WARNING: {} in {} is not a file, kept the bare name".format(", ".join(missing), ENV_FILE)
    unresolved = [exe for tool, exe in (("rscript", "Rscript"), ("python", "python")) if tool not in used]
    if unresolved and values.get("manager") == "pixi" and values.get("name"):
        note += "; no {} found for the pixi env, so run the Snakefile as `pixi run -e {} bash run.sh`".format(
            " or ".join("bin/" + exe for exe in unresolved), values["name"])
    return found, used, note


RULES_SECONDS = 5  # a slow or hung rules.js must never hold up a scaffold
CALL_CHARS = re.compile(r"^[A-Za-z0-9_.:,=()\"' +*/<>~!&|-]{1,400}$")  # no ; ` $ { } # newline: one plain call
THEME_TOKEN = re.compile(
    r"\s*(?:(?P<string>\"[^\"]*\"|'[^']*')|(?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_.]*(?:::[A-Za-z_][A-Za-z0-9_.]*)?)|(?P<punct>[(),=+-]))")
GGPLOT2_THEMES = {"theme_grey", "theme_gray", "theme_bw", "theme_linedraw", "theme_light", "theme_dark",
                  "theme_minimal", "theme_classic", "theme_void", "theme_test"}
THEME_HELPERS = re.compile(r"theme|element_[a-z_]+|unit|margin|rel|c")
THEME_CONSTANTS = {"TRUE", "FALSE", "NULL", "NA", "Inf", "True", "False", "None"}


def safe_theme_call(call, lang):
    """The packages a `theme_set(...)` call names with `::` when the call is only a chain of theme functions
    with literal arguments, else None. An allow-list: the outer call is theme_set; every other call is a
    ggplot2 theme, `pkg::theme_*`, `theme`, `element_*`, `unit`, `margin`, `rel` or `c` (Python: `theme_*`,
    `theme`, `element_*`, `plotnine.` ones); arguments are strings, numbers, TRUE/FALSE/NULL/NA, names before
    `=`, and `+`. So `get("system")(...)` and `do.call(...)` are refused, not only `system(`."""
    if not CALL_CHARS.match(call) or not call.startswith("theme_set(") or not call.endswith(")"):
        return None
    packages, pos, prev = [], 0, None
    while pos < len(call):
        match = THEME_TOKEN.match(call, pos)
        if not match or match.end() == pos:
            return None if call[pos:].strip() else packages
        pos, kind = match.end(), match.lastgroup
        text = match.group(kind)
        following = call[pos:].lstrip()[:1]
        if kind == "name":
            package, _, func = text.rpartition("::") if "::" in text else ("", "", text)
            if following == "(":
                if lang == "R":
                    ok = (func == "theme_set" and not package and prev is None) or (
                        func.startswith("theme_") if package else func in GGPLOT2_THEMES) or (
                        not package and THEME_HELPERS.fullmatch(func))
                else:
                    head, dot, tail = text.rpartition(".")
                    ok = (text == "theme_set" and prev is None) or (
                        (not dot or head == "plotnine") and re.fullmatch(r"theme(_[a-z0-9_]+)?|element_[a-z_]+", tail))
                if not ok or "." in package:
                    return None
                if package and package not in packages:
                    packages.append(package)
            elif not (following == "=" or text in THEME_CONSTANTS):
                return None
        prev = text
    return packages


def active_rules():
    """(rules, why not): lucid-coder's active learned rules through its own CLI, read only.
    Never raises: node missing, a timeout, an error exit or malformed JSON each give ([], reason)."""
    root = lucid_coder_root()
    if not root or not os.path.isfile(os.path.join(root, "scripts", "rules.js")):
        return [], "lucid-coder is not installed"
    node = shutil.which("node")
    if not node:
        return [], "node is not on PATH"
    env = dict(os.environ)  # rules.js reads its store from the data folder the lucid-coder hooks left a pointer to
    env.pop("CLAUDE_PLUGIN_DATA", None)  # this plugin's own data folder is not lucid-coder's
    pointer = os.path.join(env.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), ".lucid-coder-data")
    try:
        with open(pointer, encoding="utf-8") as handle:
            pointed = handle.read().strip()
        if pointed:
            env["CLAUDE_PLUGIN_DATA"] = pointed
    except OSError:
        pass
    seconds = float(os.environ.get("LL_RULES_SECONDS") or RULES_SECONDS)  # the override is for tests
    try:
        done = subprocess.run([node, os.path.join(root, "scripts", "rules.js"), "list", "--status", "active", "--json"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              encoding="utf-8", errors="replace", timeout=seconds, env=env)
    except subprocess.TimeoutExpired:
        return [], "reading the rules took more than {:g} s".format(seconds)
    except (OSError, subprocess.SubprocessError):
        return [], "rules.js could not run"
    if done.returncode != 0:
        return [], "rules.js exited {}".format(done.returncode)
    try:
        rules = json.loads(done.stdout)
    except ValueError:
        return [], "rules.js printed no JSON"
    if not isinstance(rules, list):
        return [], "rules.js printed no list"
    return [r for r in rules if isinstance(r, dict)], None


def theme_call(text):
    """The first theme_set(...) call in a rule's text, parentheses balanced and quotes skipped; None when
    the text has none or never closes it."""
    found = re.search(r"\btheme_set\(", text or "")
    if not found:
        return None
    depth, quote, i = 0, None, found.end() - 1
    while i < len(text):
        char = text[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return text[found.start():i + 1]
        i += 1
    return None


def language_tag(lang):
    return "R" if lang == "R" else "py"


def learned_theme(rules, lang):
    """(rule id, theme_set call) of the newest active fig.theme rule scoped to this language ("r" or "py")
    whose text holds a plain theme_set(...) call; None otherwise."""
    language = "r" if lang == "R" else "python"
    found = []
    for rule in rules:
        scope = rule.get("scope") if isinstance(rule.get("scope"), dict) else {}
        call = theme_call(rule.get("statement") if isinstance(rule.get("statement"), str) else "")
        if (rule.get("topic") == "fig.theme" and rule.get("status", "active") == "active"
                and scope.get("kind") == "language" and scope.get("language") == language
                and isinstance(rule.get("id"), str) and call
                and safe_theme_call(call, language_tag(lang)) is not None):
            found.append((rule["id"], call))
    return max(found) if found else None


def theme_text(template, lang, rules, why):
    """(theme file text, note) for code/theme.R (lang "R") or code/theme.py ("py")."""
    name = "code/theme." + lang
    language = "R" if lang == "R" else "Python"
    learned = learned_theme(rules, lang)
    if lang == "R":
        # A learned call names its own packages (`pkg::`); the template already attaches ggplot2.
        packages = [p for p in safe_theme_call(learned[1], "R") if p != "ggplot2"] if learned else ["ggpubr"]
        fallback = "theme_set(ggpubr::theme_pubr(base_size = 8))"
        values = {"THEME_NEEDS": " and ".join(["ggplot2"] + packages),
                  "THEME_LIBRARIES": "\n".join("  library({})".format(p) for p in packages),
                  "THEME_CALL": learned[1] if learned else fallback}
        used = "theme_pubr(base_size = 8)"
    else:
        fallback = 'theme_set(theme_classic(base_size=8) + theme(legend_position="top", plot_caption=element_text(ha="left")))'
        call = learned[1] if learned else fallback
        modules = sorted(set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\.\w+\(", call)))
        names = sorted(set(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\(", call)) - set(modules) | {"theme_set"})
        values = {"THEME_NEEDS": "plotnine", "THEME_CALL": call,
                  "THEME_IMPORTS": "\n".join(["import " + m for m in modules]
                                             + ["from plotnine import " + ", ".join(names)])}
        used = "plotnine theme_classic(base_size=8)"
    if learned:
        values["THEME_SOURCE"] = ("From learned rule {} (lucid-coder, topic fig.theme); "
                                  "change it with /lucid-coder:learn.".format(learned[0]))
        note = "theme from learned rule {} in {}.".format(learned[0], name)
    else:
        reason = "no active fig.theme rule for {}{}".format(language, "; " + why if why else "")
        values["THEME_SOURCE"] = "The shipped fallback ({}).".format(reason)
        note = "{} uses the shipped {} fallback ({}).".format(name, used, reason)
    return ap.fill(template, values), note


def step_format(args, root):
    """(format, where it came from): --format, else step_format in gate.json, else (None, None)."""
    if args.format:
        return args.format, "--format"
    if root is None:
        return None, None
    try:
        with open(os.path.join(root, STATE_DIR, "gate.json"), encoding="utf-8") as handle:
            value = json.load(handle).get("step_format")
    except OSError:
        return None, None
    except (ValueError, AttributeError):
        print("note: {}/gate.json does not parse; its step_format was ignored.".format(STATE_DIR))
        return None, None
    if value is None:
        return None, None
    if value not in FORMATS:
        raise Refusal('"step_format" in {}/gate.json must be one of {}; got {!r}'.format(
            STATE_DIR, ", ".join(FORMATS), value))
    return value, "step_format in {}/gate.json".format(STATE_DIR)


def parse_panels(text):
    panels, seen = [], set()
    for name in [part.strip() for part in text.split(",") if part.strip()]:
        match = PANEL.match(name)
        if not match:
            raise Refusal("panel {!r} must look like Fig1a.R or Fig1a.py".format(name))
        if match.group(1) in seen:
            raise Refusal("panel {} is named twice".format(match.group(1)))
        seen.add(match.group(1))
        panels.append({"id": match.group(1), "kind": match.group(2), "file": "plot_" + name,
                       "path": "code/plot_" + name})
    if not panels:
        raise Refusal("--panels is empty")
    return panels


WRAPPER = re.compile(r"^(\d{2})_([A-Za-z0-9][A-Za-z0-9_-]*):([a-z0-9][a-z0-9-]*)$")


def parse_wrappers(values, steps):
    """--wrapper=NN_name:skill-name, repeatable: a code/NN_name.sh stub that calls a pipeline skill's script."""
    wrappers = []
    for value in values or []:
        match = WRAPPER.match(value)
        if not match:
            raise Refusal("--wrapper {!r} must look like NN_name:skill-name (e.g. 04_de:pseudobulk-de)".format(value))
        stem = "{}_{}".format(match.group(1), match.group(2))
        if any(stem == w["stem"] or match.group(1) == w["num"] for w in wrappers) or any(
                match.group(1) == s["num"] or stem == s["stem"] for s in steps):
            raise Refusal("wrapper {} reuses the number or name of another step or wrapper".format(stem))
        wrappers.append({"file": stem + ".sh", "path": "code/" + stem + ".sh", "num": match.group(1), "stem": stem,
                         "skill": match.group(3), "dir": "outputs/" + stem})
    return wrappers


def wrapper_text(template, wrapper, name):
    """The wrapper stub; names the skill's own scripts when lucid-coder's folder holds that skill."""
    root = lucid_coder_root()
    skill_dir = os.path.join(root, "skills", wrapper["skill"]) if root else None
    scripts = sorted(os.listdir(os.path.join(skill_dir, "scripts"))) if skill_dir and os.path.isdir(
        os.path.join(skill_dir, "scripts")) else []
    return ap.fill(template, {
        "FILE": wrapper["file"], "NUM": wrapper["num"], "NAME": name, "SKILL": wrapper["skill"],
        "PATH": wrapper["path"], "DIR": wrapper["dir"],
        "SCRIPT_HINT": "# Scripts in the skill: " + ", ".join(scripts[:8]) if scripts else
        "# Name the script and its arguments below; the skill's SKILL.md lists them."})


PANELS_DIR = "outputs/panels"  # manuscript panels have their own folder, outside every numbered step


def panel_dir(steps):
    """The folder panels write into: outputs/panels, whatever the steps are."""
    return PANELS_DIR


def existing_panel_dir(dest):
    """The same folder for a folder that already has steps."""
    return PANELS_DIR


def manuscript_files(panels, panel_dir, name, dest_rel, root, templates):
    """Plot stubs, the figure map and the manuscript contract, every path repository-relative."""
    current = "{}/{}".format(dest_rel, panel_dir)  # the folder the panels write into
    files, rows, figures = {}, [], []
    for panel in panels:
        script = dest_rel + "/" + panel["path"]
        source = "{}/source_data/{}.tsv".format(current, panel["id"])
        output = "{}/figures/{}.pdf".format(current, panel["id"])
        files[panel["path"]] = ap.fill(ap.read(os.path.join(templates, "plot_panel." + panel["kind"])), {
            "FILE": panel["file"], "PANEL": panel["id"], "NAME": name, "PATH": script, "DEST": dest_rel})
        rows.append("\t".join([panel["id"], script, source, output, "[claim]", "draft"]))
        figures.append({"id": panel["id"], "script": script, "source_data": source,
                        "required_columns": ["label", "y"], "outputs": [output]})
    files["config/figure_map.tsv"] = "\n".join(["figure\tscript\tsource_data\toutput\tclaim\tstatus"] + rows) + "\n"
    contract = {"schema": "lucid-lab.manuscript_checks.v1", "figure_map": dest_rel + "/config/figure_map.tsv",
                "figures": figures}
    if os.path.isfile(os.path.join(root, "data", "DATA_MANIFEST.md")):
        contract["data_manifest"] = "data/DATA_MANIFEST.md"
    files["config/manuscript_checks.json"] = json.dumps(contract, indent=2) + "\n"
    return files


def checked(path, text):
    """Refuse a file with an unfilled placeholder or a Python stub that does not compile."""
    if "@@" in text:
        raise Refusal("unresolved template placeholder in " + path)
    if path.endswith(".py"):
        compile(text, path, "exec")


def manuscript_root(dest):
    root = ap.living_root(dest)
    if root is None:
        raise Refusal("--panels needs a git or Mycelium repository: the contract names repository-relative paths")
    if root == dest:
        raise Refusal("{} is the repository root".format(dest))
    return root


def figure_map_ids(path):
    return {line.split("\t")[0] for line in ap.read(path, "strict").splitlines()[1:]}


def contract_ids(path):
    try:
        return {figure["id"] for figure in json.loads(ap.read(path, "strict"))["figures"]}
    except (ValueError, KeyError, TypeError):
        return set()


def source_data_note(panels, dest_rel):
    """One line naming each panel's source-data table, for the plan's `Outputs:` line (verify then finds a producer)."""
    tables = ", ".join("`{}/{}/source_data/{}.tsv`".format(dest_rel, PANELS_DIR, panel["id"]) for panel in panels)
    return ("note: declare each panel's source-data table on the plan's `Outputs:` line, beside its figure, so verify "
            "can name a producer for it: " + tables + ".")


def add_panels(args, dest):
    """Retrofit a non-empty folder: write each missing manuscript file, keep every one that exists."""
    root = manuscript_root(dest)
    dest_rel = display(dest, root).replace(os.sep, "/")
    files = manuscript_files(parse_panels(args.panels), existing_panel_dir(dest), os.path.basename(dest), dest_rel,
                             root, args.templates)
    for folder in ("code", "config"):
        if os.path.islink(os.path.join(dest, folder)):
            raise Refusal("{}/{} is a symlink; nothing was changed".format(dest_rel, folder))
    for path, text in files.items():
        checked(path, text)
    for panel in parse_panels(args.panels):
        other = os.path.join(dest, "code", "plot_{}.{}".format(panel["id"], "py" if panel["kind"] == "R" else "R"))
        if os.path.lexists(other):
            raise Refusal("{} exists, so panel {} cannot also be a {} script; nothing was changed".format(
                display(other, root), panel["id"], panel["kind"]))
    missing = [path for path in sorted(files) if not os.path.lexists(os.path.join(dest, path))]
    print("{} {}/ (manuscript files only; existing files are kept)".format(
        "would add to" if args.dry_run else "added to", dest_rel))
    for path in sorted(files):
        print("  {} {}".format(("would add" if args.dry_run else "added") if path in missing else "kept", path))
    for path, known in (("config/figure_map.tsv", figure_map_ids), ("config/manuscript_checks.json", contract_ids)):
        if path not in missing:
            for panel in parse_panels(args.panels):
                if panel["id"] not in known(os.path.join(dest, path)):
                    print("WARNING: {} not in kept {}".format(panel["id"], path))
    print(source_data_note(parse_panels(args.panels), dest_rel))
    if args.dry_run:
        return 0
    for path in missing:
        os.makedirs(os.path.dirname(os.path.join(dest, path)), exist_ok=True)
        with open(os.path.join(dest, path), "x", encoding="utf-8") as handle:  # "x": never overwrite
            handle.write(files[path])
    return 0


def plan_links(paths, kind, dest, root):
    links, names = [], set()
    for raw in paths or []:
        if not os.path.exists(raw):
            raise Refusal("--{} target does not exist: {}".format(kind, raw))
        target = canonical(raw)
        name = os.path.basename(target)
        if name in names:
            raise Refusal("two --{} targets are both named {}".format(kind, name))
        names.add(name)
        link_dir = os.path.join(dest, kind)
        value = (os.path.relpath(target, link_dir) if inside(target, root) and inside(dest, root)
                 else target)
        links.append({"path": os.path.join(link_dir, name), "rel": kind + "/" + name,
                      "target": target, "value": value})
    return links


def replace_line(text, prefix, lines):
    """Swap the first line starting with prefix for lines; keep the template if lines is empty."""
    if not lines:
        return text
    out, done = [], False
    for line in text.split("\n"):
        if not done and line.startswith(prefix):
            out.extend(lines)
            done = True
        else:
            out.append(line)
    return "\n".join(out)


def stub_values(step, name, data_links):
    first = step["input"] is None
    if first:
        source = ", ".join(link["rel"] for link in data_links) or "data/ (link the inputs there)"
        notebook_input = data_links[0]["rel"] if data_links else "data/"
    else:
        source = notebook_input = step["input"]
    usage = step["output"] if first else "{} {}".format(step["input"], step["output"])
    if step["show"]:  # the Snakefile passes the input and the step folder; the script derives every output path
        usage = step["dir"] if first else "{} {}".format(step["input"], step["dir"])
    if step["kind"] == "R":
        code = ("output_path <- args[[1]]" if first
                else "input_path <- args[[1]]\noutput_path <- args[[2]]")
        if step["show"]:
            code = "step_dir <- args[[1]]" if first else "input_path <- args[[1]]\nstep_dir <- args[[2]]"
    else:
        code = ("(output_path,) = sys.argv[1:]" if first
                else "input_path, output_path = sys.argv[1:]")
        if step["show"]:
            code = "(step_dir,) = sys.argv[1:]" if first else "input_path, step_dir = sys.argv[1:]"
    return {"FILE": step["file"], "PATH": step["path"], "NUM": step["num"], "NAME": name,
            "INPUT": notebook_input if step["kind"] in ("ipynb", "qmd", "marimo") else source,
            "INPUT_PY": "Path({})".format(json.dumps(notebook_input)) if first
            else "OUTPUTS / {} / {}".format(json.dumps(step["in_stem"]), json.dumps(step["rel_in"])),
            "INPUT_R": json.dumps(notebook_input) if first
            else "file.path(OUTPUTS, {}, {})".format(json.dumps(step["in_stem"]), json.dumps(step["rel_in"])),
            "OUTPUT_PY": "STEP / {}".format(json.dumps(step["rel_out"])),
            "OUTPUT_R": "file.path(STEP, {})".format(json.dumps(step["rel_out"])),
            "STEM": step["stem"], "DIR": step["dir"],
            "OUTPUT": step["output"], "USAGE": usage, "NARGS": "1" if first else "2",
            "ARGS_CODE": code}


def notebook(template, values):
    book = json.loads(template)
    for cell in book["cells"]:
        cell["source"] = [ap.fill(line, values) for line in cell["source"]]
    return json.dumps(book, indent=1) + "\n"


def rule(step, data_links):
    out = step["dir"]  # outputs/<stem>: this step's own folder, overwritten on a rerun
    lines = ["rule {}:".format(step["rule"]), "    input:"]
    if step["input"]:
        lines.append('        prev="{}",'.format(step["input"]))
    elif data_links:
        lines.append("        data=[{}],".format(", ".join(json.dumps(l["rel"]) for l in data_links)))
    key = "notebook" if step["kind"] in ("ipynb", "marimo") else "script"
    lines.append('        {}="{}",'.format(key, step["path"]))
    lines += ["    output:"] + ['        "{}/{}",{}'.format(out, o, "  # TODO: name the real outputs" if i == 0 else "")
                               for i, o in enumerate(step["outs"])]
    if step["executed"]:
        lines.append('        "{}/{}",'.format(out, step["executed"]))
    if step["html"]:
        lines.append('        "{}",'.format(step["html"]))
    lines += ["    threads: 1",
              "    log:", '        "{}/logs/{}.log",'.format(out, step["stem"]),
              "    benchmark:", '        "{}/logs/{}.benchmark.tsv"'.format(out, step["stem"]),
              "    shell:"]
    prev = " {input.prev:q}" if step["input"] else ""
    where = "STEP_DIR={} OUTPUTS=outputs ".format(out)  # notebooks and qmd pages find their folders here
    if step["kind"] == "ipynb":
        command = (where + "{{JUPYTER:q}} nbconvert --to notebook --execute {{input.notebook:q}} "
                   "--output-dir {} --output {} > {{log:q}} 2>&1".format(out, step["file"]))
    elif step["kind"] == "marimo":  # a marimo notebook is a Python file: run it headless as a script
        command = where + "{PYTHON:q} -u {input.notebook:q} > {log:q} 2>&1"
    elif step["kind"] == "qmd":  # --output-dir mirrors the source path (code/), so move the page up; embed-resources leaves no other file
        command = (where + "{{QUARTO:q}} render {{input.script:q}} --output-dir {0} > {{log:q}} 2>&1 && "
                   "mv {0}/code/{1}.html {2} && rmdir {0}/code".format(out, step["stem"], step["html"]))
    else:  # a figure step gets its step folder and derives its outputs; any other script gets its one output
        tool = "{RSCRIPT:q}" if step["kind"] == "R" else "{PYTHON:q} -u"
        command = tool + " {input.script:q}" + prev + (" " + out if step["show"] else " {output:q}") + " > {log:q} 2>&1"
    lines.append('        THREADS + "{}"'.format(command))
    return "\n".join(lines) + "\n"


def doc_text(template, name, dest_rel, steps, data_links, code_links, root):
    text = re.sub(r"<!-- NAMING:.*?-->\s*", "", template, count=1, flags=re.S)
    text = text.replace("# [Analysis Name]", "# " + name, 1)
    text = text.replace("analysis/[analysis-name]", dest_rel).replace("[analysis-name]", name)
    text = replace_line(text, "- `[dataset-name]`", [
        "- `{}` → `{}`: [how this analysis uses it]".format(l["rel"], display(l["target"], root))
        for l in data_links])
    text = replace_line(text, "- `[algorithm-name]`", [
        "- `{}` → `{}`: [what it provides]".format(l["rel"], display(l["target"], root))
        for l in code_links])
    text = replace_line(text, "| `outputs/[filename]`", [
        "| `{}/{}` | [description] (step {}) |".format(s["dir"], out, s["num"])
        for s in steps for out in s["outs"]]
        + ["| `outputs/numbers.json` | Reportable values, written by `register_value` |"])
    if "<!-- Update as work progresses" in text:
        text = replace_line(text, "<!-- Update as work progresses", [FINDINGS_HINT])
    else:
        text = text.replace("## Key Findings\n", "## Key Findings\n\n" + FINDINGS_HINT + "\n", 1)
    section = "\n".join(
        ["## Steps", "",
         "Run in number order; `bash run.sh` runs them all through the `Snakefile`. Each step writes its own folder, "
         "`outputs/<step>/`, and a rerun overwrites it; `logs/CHANGES.md` records what changed.",
         "Plan: [plans/PLAN.md](plans/PLAN.md). Status and log: [plans/TRACKER.md](plans/TRACKER.md).", "",
         "Note for the agent: scripts live in `code/`, not in a `scripts/` folder. Each script writes only "
         "`outputs/<its stem>/`, never loose files next to `outputs/.layout`.", "",
         "| Step | File | Does | Output |", "|---|---|---|---|"]
        + ["| {} | `{}` | [what it does] | `{}` |".format(s["num"], s["path"], s["output"])
           for s in steps]) + "\n"
    if "\n## Reproducibility" in text:
        return text.replace("\n## Reproducibility", "\n" + section + "\n## Reproducibility", 1)
    return text.rstrip("\n") + "\n\n" + section


def report_text(template, name, doc_name, dest_rel, steps, data_links):
    """The Quarto report: a mermaid chain of the steps, one Methods and one Results tab per step."""
    nodes = []
    for step in steps:
        nodes.append('s{0}["{1}"] --> o{0}[("{2}")]'.format(step["num"], step["path"], step["output"]))
    lines = ["flowchart LR"]
    if data_links:
        lines.append("    " + " & ".join('d{}[("{}")]'.format(i, l["rel"]) for i, l in enumerate(data_links))
                     + " --> " + nodes[0])
    else:
        lines.append("    " + nodes[0])
    for before, node in zip(steps, nodes[1:]):
        lines.append("    o{} --> {}".format(before["num"], node))
    methods, results = [], []
    for step in steps:
        title = "### {} {}".format(step["num"], step["stem"][3:].replace("_", " "))
        methods.append("\n".join([
            title, "",
            "[What this step does, in two sentences.] Script: [`{0}`](../{0}). Output: `{1}`."
            .format(step["path"], step["output"]), "",
            '```{{.{} filename="{}"}}'.format(step["lang"], step["path"]),
            "# [the 5-15 lines that do the work, with their line range]", "```", ""]))
        figure = "{}/figures/{}_[what-it-shows].png".format(step["dir"], step["num"])
        results.append("\n".join([
            title, "",
            "**Question.** [What this tab answers, as one question.]", "",
            "**Approach.** [The data, the model or test, the multiplicity family, in one or two sentences.]", "",
            "**Conclusion.** [The answer with its size and what it does not show.]", "",
            "- [Conclusion] ([figure](../{0}), panel A). [agent-derived: `{0}`]".format(figure), "",
            "![Figure N. [caption]. `{0}`](../{0})".format(figure), "",
            "Inspected `{}`: [groups, n, axes, interval type; any defect].".format(figure), ""]))
    return ap.fill(template, {"NAME": name, "DOC": doc_name, "DEST": dest_rel.replace(os.sep, "/"),
                           "MERMAID": "\n".join(lines), "METHODS": "\n".join(methods),
                           "RESULTS": "\n".join(results)})


def manifest_entry(root, basename):
    """The DATA_MANIFEST.md entry that mentions `basename`: its nearest heading, else "listed"; "not listed"
    when the manifest is missing or does not mention it."""
    try:
        lines = ap.read(os.path.join(root, "data", "DATA_MANIFEST.md")).splitlines()
    except (OSError, TypeError):
        return "not listed"
    heading = ""
    for line in lines:
        if line.startswith("#"):
            heading = line.lstrip("#").strip().strip("`")
        if basename in line:
            return heading or "listed"
    return "not listed"


def source_rows(data_links, root):
    """One data/SOURCES.md row per --data link; the plan column stays empty until a plan names the file."""
    return ["| `{}` | `{}` | {} | |".format(os.path.basename(l["target"]), display(l["target"], root),
                                          manifest_entry(root, os.path.basename(l["target"])))
            for l in data_links]


def report_rows(name, has_report):
    """reports/README.md rows: what the scaffold wrote there, with no run yet."""
    rows = []
    if has_report:
        rows += ["| `{}.qmd` | the record | | report |".format(name),
                 "| `{}.html` | its render | | quarto render |".format(name)]
    rows.append("| `report.scss`, `report-dark.scss` | theme, DESIGN.md tokens | — | you |")
    return rows


def find_doc_template(option, root, templates):
    if option:
        if not os.path.isfile(option):
            raise Refusal("--doc-template not found: {}".format(option))
        return option, option
    if root:
        try:
            plugin = ap.read(os.path.join(root, ".mycelium", "plugin-root")).strip()
        except OSError:
            plugin = ""
        candidate = os.path.join(plugin, MYCELIUM_TEMPLATE) if plugin else ""
        if candidate and os.path.isfile(candidate):
            return candidate, "Mycelium's template at " + candidate
    integrated = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(templates)), "..", "..", MYCELIUM_TEMPLATE))
    if os.path.isfile(integrated):
        return integrated, "the bundled copy at " + integrated
    fallback = os.path.join(templates, "analysis-readme.md")
    if os.path.isfile(fallback):
        return fallback, "the bundled copy at " + fallback
    raise Refusal("analysis-readme.md template not found under {}".format(integrated))


def ignored(root, probes):
    """Map each probe path that git ignores to the rule that ignores it."""
    rels = {os.path.relpath(path, root): shown for path, shown in probes if inside(path, root)}
    if not rels:
        return {}
    result = git(root, "check-ignore", "-v", "--no-index", *sorted(rels))
    if result is None or result.returncode not in (0, 1):
        return {}
    found = {}
    for line in result.stdout.splitlines():
        rule_text, _, rel = line.partition("\t")
        if rel in rels:
            found[rels[rel]] = rule_text
    return found


# ---------------------------------------------------------------- --migrate: loaded from sibling migrate_layout.py

OLD = ".pre-0.27"


def load_migrate(templates=None):
    """Load sibling migrate_layout.py stdin-safely via --templates parent or __file__."""
    scripts_dir = None
    if templates:
        scripts_dir = os.path.join(os.path.dirname(os.path.abspath(templates)), "scripts")
    else:
        here = globals().get("__file__")
        if here:
            scripts_dir = os.path.dirname(os.path.abspath(here))
    if scripts_dir and scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    sys.dont_write_bytecode = True
    import migrate_layout
    migrate_layout.bind(ap, Refusal, display, ignored)
    return migrate_layout


def migrate(args, dest):
    return load_migrate(args.templates).migrate(args, dest)


def install(dest, files):
    return load_migrate().install(dest, files)


def main(argv):
    parser = argparse.ArgumentParser(prog="new_analysis")
    parser.add_argument("--dest", required=True, help="folder to create, e.g. analysis/<name>")
    parser.add_argument("--steps", help="comma-separated NN_name.{R,py,ipynb,qmd,marimo.py}; a name with no extension "
                        "takes --format")
    parser.add_argument("--format", choices=FORMATS, help="step format (default: step_format in "
                        ".lucid-lab/gate.json); alone, it sets the default steps' extension")
    parser.add_argument("--lang", choices=sorted(LANGS), default="r", help="language of qmd steps")
    parser.add_argument("--data", action="append", help="file or folder to link into data/")
    parser.add_argument("--code", action="append", help="file or folder to link into code/")
    parser.add_argument("--doc-template", help="analysis doc template (default: Mycelium's)")
    here = globals().get("__file__")
    default_templates = (os.path.join(os.path.dirname(os.path.abspath(here)), "..", "templates")
                         if here and os.path.isfile(here) else None)
    parser.add_argument("--templates", default=default_templates, help="this skill's templates/")
    parser.add_argument("--panels", help="comma-separated manuscript panels, e.g. Fig1a.R,Fig1b.py")
    parser.add_argument("--wrapper", action="append", help="NN_name:skill-name, repeatable: a code/NN_name.sh stub that "
                        "calls that pipeline skill's script (the gate ignores scripts outside the repository)")
    parser.add_argument("--dry-run", action="store_true", help="report what would change, write nothing")
    parser.add_argument("--migrate", action="store_true", help="move a run-folder analysis (--dest, existing) to step folders")
    parser.add_argument("--apply", action="store_true", help="with --migrate: install the .new files, keep the originals as *.pre-0.27")
    parser.add_argument("--seed", help="with --migrate and --apply: step=run,step=run; copy each step's declared outputs out of outputs/<run>/")
    args = parser.parse_args(argv)
    if not args.templates or not os.path.isdir(args.templates):
        parser.error("--templates=<skill-dir>/templates is required when run from stdin")
    load_paths(args.templates)

    try:
        return scaffold(args)
    except (Refusal, OSError) as refusal:
        print("refused: {}".format(refusal))
        return 1


def scaffold(args):
    dest = canonical(args.dest)
    if args.migrate or args.apply or args.seed:
        if args.wrapper:
            raise Refusal("--wrapper applies to a new scaffold, not to --migrate")
        return migrate(args, dest)
    if os.path.islink(dest):
        raise Refusal("destination is a symlink; nothing was changed")
    if os.path.exists(dest) and not os.path.isdir(dest):
        raise Refusal("{} exists and is not a folder".format(args.dest))
    if os.path.isdir(dest) and os.listdir(dest):
        if args.panels:
            if args.wrapper:
                raise Refusal("--wrapper applies to a new scaffold, not to adding panels")
            return add_panels(args, dest)
        raise Refusal("{} exists and is not empty; nothing was changed".format(args.dest))
    root = manuscript_root(dest) if args.panels else ap.living_root(dest)
    if root == dest:
        raise Refusal("{} is the repository root".format(args.dest))
    mycelium = root is not None and os.path.isdir(os.path.join(root, ".living"))
    name = os.path.basename(dest)
    dest_rel = display(dest, root)
    fmt, fmt_source = step_format(args, root)
    steps = parse_steps(args.steps or (",".join(n + "." + EXT.get(fmt, fmt) for n in DEFAULT_NAMES) if fmt else DEFAULT_STEPS),
                        fmt, args.lang)
    qmd = any(s["kind"] == "qmd" for s in steps)
    data_links = plan_links(args.data, "data", dest, root)
    code_links = plan_links(args.code, "code", dest, root)
    doc_name = name.upper().replace("-", "_") + ".md" if mycelium else "README.md"
    template_path, template_note = find_doc_template(args.doc_template, root, args.templates)
    templates = args.templates
    today = datetime.date.today().isoformat()

    files = {}
    for step in steps:
        values = stub_values(step, name, data_links)
        source = ap.read(os.path.join(templates, step["stub"]))
        files[step["path"]] = notebook(source, values) if step["kind"] == "ipynb" else ap.fill(source, values)
    tools, env_used, env_note = interpreters(root)
    files["Snakefile"] = ap.fill(ap.read(os.path.join(templates, "Snakefile")), {
        "NAME": json.dumps(name)[1:-1], "DEST": json.dumps(dest_rel)[1:-1],
        "RSCRIPT": json.dumps(tools["rscript"]), "PYTHON": json.dumps(tools["python"]),
        "JUPYTER": json.dumps(tools["jupyter"]),
        "ENV_NOTE": "defaults from " + ENV_FILE if env_used else "defaults are the names on PATH",
        "LAST_OUTPUTS": "\n".join(['        "{}/{}",'.format(steps[-1]["dir"], out) for out in steps[-1]["outs"]]
                                  + (['        "{}",'.format(steps[-1]["html"])] if steps[-1]["html"] else [])),
        "RULES": "\n\n".join(rule(step, data_links) for step in steps).rstrip("\n")})
    files["logs/.gitkeep"] = files["outputs/.gitkeep"] = ""  # git drops empty folders; SLURM needs logs/ after a clone
    files["outputs/.layout"] = "layout: steps\nversion: 1\n"  # the explicit marker ap.runs() reads
    rules, rules_why = active_rules()  # learned fig.theme rules; fails open to the shipped theme
    theme_notes = []
    for theme in CODE_THEMES:  # every figure script sources the one theme
        files["code/" + theme], note = theme_text(ap.read(os.path.join(templates, theme)), theme.split(".")[1],
                                                  rules, rules_why)
        theme_notes.append(note)
    wrappers = parse_wrappers(args.wrapper, steps)
    for wrapper in wrappers:
        files[wrapper["path"]] = wrapper_text(ap.read(os.path.join(templates, "wrapper.sh")), wrapper, name)
    files["data/SOURCES.md"] = ap.fill(ap.read(os.path.join(templates, "SOURCES.md")), {
        "SOURCE_ROWS": "\n".join(source_rows(data_links, root))})
    files["run.sh"] = ap.fill(ap.read(os.path.join(templates, "run.sh")), {"NAME": name})
    files["run.sbatch"] = ap.fill(ap.read(os.path.join(templates, "run.sbatch")), {"NAME": name})
    files[doc_name] = doc_text(ap.read(template_path), name, dest_rel, steps, data_links,
                               code_links, root)
    if qmd:  # each qmd step renders its page into its own outputs/<stem>/ folder
        files["_quarto.yml"] = ap.read(os.path.join(templates, "_quarto.yml"))
    report = "reports/" + name + ".qmd"
    if not all(s["kind"] == "qmd" for s in steps):
        files[report] = report_text(ap.read(os.path.join(templates, "report.qmd")), name, doc_name, dest_rel,
                                    steps, data_links)
    for theme in THEMES:  # report.qmd and _quarto.yml both name these (DESIGN.md tokens)
        files["reports/" + theme] = ap.read(os.path.join(templates, theme))
    files["reports/README.md"] = ap.fill(ap.read(os.path.join(templates, "reports-README.md")), {
        "REPORT_ROWS": "\n".join(report_rows(name, report in files))})
    if args.panels:
        files.update(manuscript_files(parse_panels(args.panels), panel_dir(steps), name, dest_rel.replace(os.sep, "/"), root, templates))
    folders = DIRS + (["config"] if args.panels else [])
    inputs = ", ".join(display(l["target"], root) for l in data_links) or (
        "[repository paths of the sample table, config, or raw-data folder; or none]")
    plan_rows = ["| S{} | `{}/{}` | [choice] | [repo: / user / inherited: / default:] | [check] |".format(
        s["num"], dest_rel, s["path"]) for s in steps]
    plan_rows += ["| S{} | `{}/{}` | runs the {} skill script | [repo: / user / inherited: / default:] | [check] |".format(
        w["num"], dest_rel, w["path"], w["skill"]) for w in wrappers]
    files["plans/PLAN.md"] = ap.fill(ap.read(os.path.join(templates, "PLAN.md")), {
        "NAME": name, "INPUTS": inputs, "PLAN_ROWS": "\n".join(plan_rows)})
    ids = ["S" + s["num"] for s in steps]
    tracker_rows = ["| {} | `{}` | todo | {} | [how to check it worked] |".format(ident, s["path"], before or "\u2014")
                    for ident, before, s in zip(ids, [None] + ids, steps)]
    tracker_rows += ["| S{} | `{}` | todo | \u2014 | [how to check it worked] |".format(w["num"], w["path"]) for w in wrappers]
    files["plans/TRACKER.md"] = ap.fill(ap.read(os.path.join(templates, "TRACKER.md")), {
        "NAME": name, "DOC": doc_name, "DATE": today, "TRACKER_ROWS": "\n".join(tracker_rows)})

    probes = [(os.path.join(dest, path), path) for path in sorted(files) if not path.endswith(".gitkeep")]
    probes += [(os.path.join(dest, d, "placeholder"), d + "/") for d in folders]
    hidden = ignored(root, probes) if root else {}

    verb = "would create" if args.dry_run else "created"
    if not args.dry_run:
        parent = os.path.dirname(dest)
        os.makedirs(parent, exist_ok=True)
        lock = os.path.join(parent, "." + name + ".scaffold.lock")
        fd = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            stage = tempfile.mkdtemp(prefix="." + name + ".stage-", dir=parent)
            try:
                for folder in folders:
                    os.mkdir(os.path.join(stage, folder))
                for path, text in files.items():
                    checked(path, text)
                    if path.endswith(".marimo.py"):
                        compile(text, path, "exec")
                    if path.endswith(".ipynb"):
                        book = json.loads(text)
                        for cell in book["cells"]:
                            if cell["cell_type"] == "code":
                                compile("".join(cell["source"]), path, "exec")
                    with open(os.path.join(stage, path), "x", encoding="utf-8", errors="surrogateescape") as handle:
                        handle.write(text)
                        handle.flush()
                        os.fsync(handle.fileno())
                os.chmod(os.path.join(stage, "run.sh"), 0o755)
                for wrapper in wrappers:
                    os.chmod(os.path.join(stage, wrapper["path"]), 0o755)
                umask = os.umask(0)
                os.umask(umask)
                os.chmod(stage, 0o777 & ~umask)  # mkdtemp makes it 0700; a lab folder follows the umask
                for link in data_links + code_links:
                    os.symlink(link["value"], os.path.join(stage, link["rel"]))
                if os.path.lexists(dest):
                    if os.path.islink(dest) or not os.path.isdir(dest) or os.listdir(dest):
                        raise Refusal("destination changed or is not empty; nothing was changed")
                os.rename(stage, dest)  # Atomic replacement also accepts an existing empty folder.
            finally:
                if os.path.exists(stage):
                    shutil.rmtree(stage)
        finally:
            os.close(fd)

    print("{} {}/ (doc {} from {})".format(verb, dest_rel, doc_name, template_note))
    for path in [s["path"] for s in steps] + [w["path"] for w in wrappers] + ["Snakefile", "run.sh", "run.sbatch", doc_name,
                                              "plans/PLAN.md", "plans/TRACKER.md", "reports/README.md", "data/SOURCES.md"] + [
                                                  p for p in ("_quarto.yml", report) if p in files] + [
                                                  "reports/" + t for t in THEMES] + ["code/" + t for t in CODE_THEMES] + sorted(
                                                  p for p in files if p.startswith(("config/", "code/plot_"))) + [
                                                  d + "/" for d in folders]:
        print("  " + path)
    for link in data_links + code_links:
        print("  {} -> {}".format(link["rel"], link["value"]))
    print("note: " + env_note + ".")
    if args.panels:
        print(source_data_note(parse_panels(args.panels), dest_rel.replace(os.sep, "/")))
    for note in theme_notes:
        print("note: " + note)
    for wrapper in wrappers:
        print("note: {0} calls the {1} skill and is not in the Snakefile; run it with `bash {0}`, or add a rule that "
              "does. Set LUCID_CODER_ROOT if lucid-coder is not found.".format(wrapper["path"], wrapper["skill"]))
    if fmt:
        print("note: default steps are .{} ({}).".format(fmt, fmt_source))
    for step in (s for s in steps if s["kind"] == "marimo"):
        print("note: {0} runs headless as a Python script; `marimo edit {0}` opens it, and `marimo export html {0} "
              "-o {1}` renders a page the report can link (it executes the notebook: a gated run).".format(
                  step["path"], step["html"] or "outputs/{}/{}.html".format(step["stem"], step["stem"])))
    if qmd:
        print("note: qmd steps are rendered by quarto into outputs/<stem>/ ({} engine); the Snakefile needs quarto "
              "on PATH, or --config quarto=/path/to/quarto.".format("knitr" if args.lang == "r" else "jupyter"))
    for shown in sorted(hidden):
        if shown in UNTRACKED_OK:
            print("note: git ignores {}/{} ({}); its contents stay out of git.".format(
                dest_rel, shown, hidden[shown]))
        else:
            print("WARNING: git ignores {}/{} ({}); it would never be committed. Pick another "
                  "location or ask before changing the ignore rule.".format(
                      dest_rel, shown, hidden[shown]))
    if mycelium:
        if not inside(dest, os.path.join(root, "analysis")):
            print("note: outside analysis/; Mycelium's analyze and validate_structure find it only "
                  "through an analysis/ANALYSIS_MANIFEST.md pointer.")
        if not MYCELIUM_NAME.match(name):
            print("note: Mycelium names analyses in lowercase-with-hyphens (e.g. dose-response-v2).")
        for link in data_links:
            if not inside(link["target"], os.path.join(root, "data")):
                print("note: {} is not under data/; register it with /lucid-lab:core ingest so it has a "
                      "data/DATA_MANIFEST.md entry.".format(display(link["target"], root)))
        print("suggested analysis/ANALYSIS_MANIFEST.md entry, for /lucid-lab:analyze to add:")
        print("\n".join("  " + line for line in [
            "### " + name, "```yaml", "name: " + name, "status: draft", "created: " + today,
            "last_updated: " + today,
            "datasets: [{}]".format(", ".join(os.path.basename(l["target"]) for l in data_links)),
            "algorithms: [{}]".format(", ".join(os.path.basename(l["target"]) for l in code_links)),
            "parent_analysis: null", "key_findings: []", "report: null", "tags: []", "```"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
