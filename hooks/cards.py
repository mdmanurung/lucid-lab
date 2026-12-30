"""Approval, procedure, amendment, and freeze cards for the plan-approval gate.

Also holds plan `Inputs:` / `Outputs:` line parsing, overlap detection, coverage summaries,
and validation-binding card rendering. `hooks/gate.py` imports and re-exports every public
symbol here so external callers and `mock.patch.object(gate, ...)` keep working.
Stdlib-only.
"""

import collections
import fnmatch
import os
import re
import sys
import textwrap
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from pinning import (
    changed_pins,
    diff_counts,
    fingerprint,
    hash_budget,
    keep_snapshot,
    method,
    number_lines,
    pin_changes,
    pin_lines,
    plan_inputs,
    read_repins,
    script_diff,
    script_lines,
    script_state,
    script_text,
    unchanged,
    unread_lines,
)
from plantable import path_in_plan, plan_grants, plan_paths_in, plan_rows, plan_table
from shellwords import PATHLIKE, SCRIPT_EXT, gated_rel, repo_relative
import watchdog

STATE_DIR = ".lucid-lab"

INPUTS_LINE = re.compile(r"^[\s>*_`-]*inputs[\s*_`]*:(.*)$", re.IGNORECASE | re.MULTILINE)
OUTPUTS_LINE = re.compile(r"^[\s>*_`-]*outputs[\s*_`]*:(.*)$", re.IGNORECASE | re.MULTILINE)
OUTPUT_WORD = re.compile(r"[\w./~*?\[\]-]+")
OUTPUT_SHORTHAND = re.compile(r"(?<![^\s`(,])(?:\u2026|\.\.\.)[^\s`,;()]*")  # `…_x.csv`: a prefix left out
OUTPUT_BRACES = re.compile(r"[^\s`,;()]*\{[^\s`;()]*")
MAX_OUTPUT_WORDS = 200

# What an `Inputs:` or `Outputs:` line names, read as literal paths. Nothing is evaluated: a shell
# expression, a pattern an Inputs line cannot use, a quote left open, or an expansion cut short is
# reported in `notes` and its text is never read as paths, so a fragment cannot stand for the file.
MAX_PATH_LINE = 4000   # characters of one line that are read
MAX_PATHS = 500        # paths read from one kind of line
EXPRESSION = re.compile(r"\S*\$(?:\([^)]*\)|[\w({])\S*")   # $VAR, ${VAR}, $(command ...)
PATTERN = re.compile(r"[{}*]|\?(?=[\w./])")           # a glob or brace pattern
LISTED = re.compile(r",\s+\S")                         # `a.tsv, b.tsv` inside one pair of quotes
QUOTE_END = " \t,;:)].`"                                # what may follow a closing single quote

UNIGNORED = ("Warning: `{0}/` is not in .gitignore, so Mycelium's stop check counts the gate's receipts "
             "as session changes. Fix: add `{0}/` to .gitignore (lucid-lab init does this).").format(STATE_DIR)

# ---------------------------------------------------------------- the procedure card
# What the user reads to check a plan: its question, goal, steps with their choices and checks,
# and everything the gate would let run. Display only: the gate still approves from plan_table,
# and nothing quoted here is read back as a path or a command.

CARD_STEPS = 15    # steps shown at all; the plan above lists the rest
CARD_CELL = 200   # a choice or a check is quoted up to this many characters
CARD_PREFIX = 12   # a shared path prefix is stripped when it is at least this long
LINT_EXT = (".py", ".R", ".r", ".ipynb", ".qmd", ".Rmd", ".rmd")  # what verify's lint reads
LINT_SECONDS = 8   # each language's linter gets this long on the card; verify's own check gets longer
CARD_WIDTH = 250   # no line of the card, except a grant or a diff line, is longer
CARD_WRAP = 72     # the compact card wraps its question and checks at this width
ABS_PATH = re.compile(r"(?<![\w./~-])/[^\s`|'\"]+")
CONTROL = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|[\x00-\x1f\x7f]")
APPROVE_WORDS = re.compile(r"approve\s+(?:plan|amendment|freeze|resume)", re.IGNORECASE)
DONE_MARK = re.compile(r"\s*\(done\)", re.IGNORECASE)
FLAG_WORDS = re.compile(r"\b(fail\w*|flag\w*|warn\w*|error\w*|diverg\w*|mismatch\w*|unverified)\b",
                        re.IGNORECASE)
QUESTION_LINE = re.compile(r"^>\s*Question[^:]*:\s*(.*)$", re.MULTILINE)
OBJECTIVE_LINE = re.compile(r"^[\s>*_`-]*objective[\s*_`]*[.:]?[\s*_`]*(.*)$", re.IGNORECASE)
EVIDENCE_HEAD = re.compile(r"^[\s>*_`-]*evidence\b", re.IGNORECASE)
FACTS_LINE = re.compile(r"^Facts:.*$", re.MULTILINE)
EVIDENCE_TAG = re.compile(r"\s*\[(agent-derived|agent-asserted|human-stated)[^\]]*\]\s*$")
TAG_WORD = {"agent-derived": "derived", "agent-asserted": "asserted", "human-stated": "stated"}

FREEZE_MAX_SCRIPTS = 20  # more changed scripts than this are listed without diffs
FREEZE_DIFF_LINES = 40  # diff lines shown per script
FREEZE_DIFF_TOTAL = 200
GAPS_SECONDS = 4  # the freeze card's look at `verify report` must leave the 10 s prompt hook room

_gate = None


def _bind(gate_module):
    global _gate
    if _gate is None or gate_module.__name__ == "gate":
        _gate = gate_module


def _g(name, default=None):
    mod = sys.modules.get("gate") or _gate
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    if default is not None:
        return default
    import gate as mod
    return getattr(mod, name)


def invalid_card(digest, errors):
    """The card of a plan whose blocks are invalid: the problems, and no offer to approve."""
    lines = ["lucid-lab \u00b7 plan {} cannot be approved: its validation-bindings or exact-execution "
             "block is invalid".format(digest)]
    lines += ["  - " + clean(error, 300) for error in errors[:12]]
    lines += ["  \u2026 and {} more".format(len(errors) - 12)] * (len(errors) > 12)
    lines.append("Fix the block and show the plan again; nothing here can be approved as written.")
    return "\n".join(lines)


def invocation_note(root, config, check, plan):
    """Whether a check's invocation would be seen by the gate, and covered by this plan's table."""
    import shlex
    command = " ".join(shlex.quote(word) for word in check["invocation"])
    runs = list(_g("analyse_command")(command, root, root, config))
    if not runs:
        return ("not gated, so its runs are not recorded: put the test under a gated path or add its folder to "
                "`gated_paths` in gate.json")
    covering = _g("covering")
    if all(covering(root, run[1], run[2], [{"plan": plan}]) for run in runs):
        return "gated, named in the plan table"
    return "gated but not named in the plan table, so a run would be denied"


def validation_lines(root, config, plan, validation):
    """The card's lines for a plan's validation bindings: one per check."""
    if not validation:
        return []
    lines = ["Validation bindings (the gate pins the files; `declared by` is the plan's own claim, not verified)"]
    for check in validation["checks"]:
        lines.append("  " + clean("{} \u00b7 row {} \u00b7 {} \u00b7 declared by {} \u00b7 {} test file{} pinned \u00b7 runs "
                           "`{}`: {}".format(
                               check["id"], check["plan_row"], "required" if check["required"] else "optional",
                               check["defined_by"], len(check["files"]), "" if len(check["files"]) == 1 else "s",
                               " ".join(check["invocation"]), invocation_note(root, config, check, plan)), CARD_WIDTH - 2))
    return lines


def validation_denial(stale):
    """The deny text for pinned validation files that changed: [(plan hash, [(check id, path, state)])]."""
    lines = []
    for digest, changes in stale:
        lines.append("lucid-lab gate: blocked because a validation file pinned by plan {} is no longer as "
                     "approved:".format(digest))
        lines.extend("  - check {}: {} {}".format(check, path, state) for check, path, state in changes)
        lines.append("An approved acceptance expectation is frozen with the plan, and a changed expectation does "
                     "not carry the old acceptance evidence. The plan must be shown and approved again: present "
                     "it, and the user approves the new files with `approve`. Do not work around this "
                     "block.")
    return lines


def bullets(items, limit=10):
    items = list(items)
    return ["    \u2022 " + item for item in items[:limit]] + (
        ["    \u2026 and {} more".format(len(items) - limit)] if len(items) > limit else [])


def scope_lines(root, plan, config):
    """Which gated runs approving this plan would let through."""
    if not plan_table(plan).strip():
        return ["  Runs allowed: none (the plan has no plan table; only its paths and commands count)"]
    paths, commands = plan_grants(root, plan, config)
    runs = paths + commands
    if not runs:
        return ["  Runs allowed: none (the plan table names no gated script, folder, or command)"]
    return ["  Runs allowed \u00b7 broad grant: any arguments"] + bullets(runs)


def expand_braces(word, limit=MAX_OUTPUT_WORDS):
    """`a_{x,y}.csv` -> `a_x.csv`, `a_y.csv`, every group in turn; `{sample}` (no comma) -> `*`.
    At most `limit` words: a longer expansion is cut, so ask for one more than you accept."""
    match = re.search(r"\{([^{}]*)\}", word)
    if not match:
        return [word]
    head, tail = word[:match.start()], word[match.end():]
    parts = match.group(1).split(",") if "," in match.group(1) else ["*"]
    return [w for part in parts for w in expand_braces(head + part + tail, limit)][:limit]


def path_note(item, reason):
    return "`{}` {}".format(clean(item, 60), reason)


def closing_quote(line, start):
    """Index of the quote that closes the one at `start`, or -1. A single quote closes only before
    a space or punctuation, so `'data/o'brien.tsv'` is one path."""
    if line[start] != "'":
        return line.find(line[start], start + 1)
    for k in range(start + 1, len(line)):
        if line[k] == "'" and (k + 1 == len(line) or line[k + 1] in QUOTE_END):
            return k
    return -1


def split_quoted(line):
    """(pieces, notes): `line` as ("text", unquoted run) and ("quoted", literal) pieces. A backtick
    or a double quote opens anywhere; a single quote only after a space or an opening mark, so an
    apostrophe in prose is not one. Nothing after a quote left open is read."""
    pieces, notes, start, i = [], [], 0, 0
    while i < len(line):
        mark = line[i]
        if mark == "`" or (mark in "'\"" and (i == 0 or line[i - 1] in " \t(,;:=[")):
            end = closing_quote(line, i)
            if end < 0:
                notes.append(path_note(line[i:], "opens a quote that is never closed; nothing after it is read"))
                return pieces + [("text", line[start:i])], notes
            pieces += [("text", line[start:i]), ("quoted", line[i + 1:end])]
            start = i = end + 1
        else:
            i += 1
    return pieces + [("text", line[start:])], notes


def quoted_problem(item, root=None, pattern=True):
    """Why the text between quotes is not one literal path, or None. A name that exists is always
    taken as written (`root` known); a pattern is an error only where `pattern` is true."""
    if not item.strip():
        return "an empty quotation names no path"
    if re.search(r"\$(?:\(|[\w{])", item):
        return "is a shell expression; it is not evaluated, so name the literal path"
    if root is not None and os.path.exists(os.path.join(root, os.path.expanduser(item.strip()))):
        return None
    if pattern and PATTERN.search(item):
        return "is a pattern, not a path; name each file"
    if LISTED.search(re.sub(r"\{[^{}]*\}", "", item)):
        return "holds more than one path; put each in its own quotes"
    return None


def read_inputs(text, root=None):
    """(words, notes) for the plan's `Inputs:` lines; words is None without one. Quoted paths are
    kept whole (a quoted name that exists as written is taken even when it looks like a pattern,
    which needs `root`); unquoted words are the simple paths read since 0.9.x."""
    lines = INPUTS_LINE.findall(text)
    if not lines:
        return None, []
    words, notes = [], []

    def add(word):
        if word and word not in words and len(words) < MAX_PATHS:
            words.append(word)
        elif len(words) == MAX_PATHS and word not in words:
            notes.append("more than {} paths on the `Inputs:` lines; the rest are not read".format(MAX_PATHS))

    for line in lines:
        if len(line) > MAX_PATH_LINE:
            notes.append(path_note(line[:30], "starts a line longer than {} characters; the rest is not read".format(MAX_PATH_LINE)))
        pieces, found = split_quoted(line[:MAX_PATH_LINE])
        notes += found
        for kind, piece in pieces:
            if kind == "quoted":
                problem = quoted_problem(piece, root)
                if problem:
                    notes.append(path_note(piece, problem) if piece.strip() else problem)
                else:
                    add(piece.strip()[2:] if piece.strip().startswith("./") else piece.strip())
                continue
            piece = EXPRESSION.sub(lambda m: notes.append(path_note(
                m.group(0), "is a shell expression; it is not evaluated, so name the literal path")) or " ", piece)
            tokens, skip = piece.split(), False
            for token in tokens:
                core = re.sub(r"^(\*+|_+)(.+?)\1$", r"\2", token)
                if skip:
                    skip = False
                elif core.endswith("\\"):
                    notes.append(path_note(core, "ends in a backslash; quote a path that has a space"))
                    skip = True  # the rest of the name is the next word
                elif PATTERN.search(core) and ("/" in core or re.search(r"\.\w", core)):
                    folder = core[:PATTERN.search(core).start()].rpartition("/")[0]
                    notes.append(path_note(core, "is a pattern, not a path; name each file" + (
                        " (its folder `{}` is pinned instead)".format(folder) if folder else "")))
                    add(folder[2:] if folder.startswith("./") else folder)
                else:
                    for word in PATHLIKE.findall(token):
                        word = word.rstrip(".,;:")
                        add(word[2:] if word.startswith("./") else word)
    return words, notes


def read_outputs_notes(text):
    """(words, shorthand, notes) on the plan's `Outputs:` lines, or (None, [], []) without one. A
    `{a,b}` list is expanded and a `<name>` placeholder read as `*`; a word starting with `…` or
    `...` names no path, so it is set aside as shorthand for the card and verify to flag. A quoted
    path is kept whole, spaces and all."""
    lines = OUTPUTS_LINE.findall(text)
    if not lines:
        return None, [], []
    words, shorthand, notes = [], [], []

    def expand(item):
        found = expand_braces(item, MAX_OUTPUT_WORDS + 1)
        if len(found) > MAX_OUTPUT_WORDS:
            notes.append(path_note(item, "expands to more than {} paths; name them".format(MAX_OUTPUT_WORDS)))
        elif any("{" in w or "}" in w for w in found):
            notes.append(path_note(item, "has unbalanced braces"))
        else:
            return found
        return []

    for line in lines:
        if len(line) > MAX_PATH_LINE:
            notes.append(path_note(line[:30], "starts a line longer than {} characters; the rest is not read".format(MAX_PATH_LINE)))
        pieces, found = split_quoted(line[:MAX_PATH_LINE])
        notes += found
        for kind, piece in pieces:
            if kind == "quoted":
                problem = quoted_problem(piece, pattern=False)
                if problem:
                    notes.append(path_note(piece, problem) if piece.strip() else problem)
                elif piece.strip().startswith(("\u2026", "...")):
                    shorthand += [piece.strip()] * (piece.strip() not in shorthand)
                else:
                    words += expand(re.sub(r"<[\w-]+>", "*", piece.strip()))
                continue
            piece = EXPRESSION.sub(lambda m: notes.append(path_note(
                m.group(0), "is a shell expression; it is not evaluated, so name the literal path")) or " ", piece)
            shorthand += [w for w in OUTPUT_SHORTHAND.findall(piece) if w not in shorthand]
            piece = re.sub(r"<[\w-]+>", "*", OUTPUT_SHORTHAND.sub(" ", piece))
            piece = OUTPUT_BRACES.sub(lambda m: " ".join(expand(m.group(0))) or " ", piece)
            words += OUTPUT_WORD.findall(piece)
    for word in plain_output_words(words):
        notes.append(path_note(word, "has no `/` or `.`, so it names no path; name the full path"))
    return words, shorthand, notes


def plain_output_words(words):
    """The words from an `Outputs:` line that name no path (no `/` and no `.`), `none` aside."""
    plain = []
    for word in words:
        word = word.rstrip(".,;:")
        if word and word.lower() != "none" and "/" not in word and "." not in word and word not in plain:
            plain.append(word)
    return plain


def read_outputs(text):
    """(words, shorthand) on the plan's `Outputs:` lines, or (None, []) without one; see read_outputs_notes."""
    return read_outputs_notes(text)[:2]


def output_words(text):
    """The paths on the plan's `Outputs:` lines, or None when it has none."""
    found = read_outputs(text)[0]
    if found is None:
        return None
    words = []
    for word in found:
        word = word.rstrip(".,;:")
        if ("/" in word or re.search(r"\.\w+$", word)) and word not in words:
            words.append(word)
    return words


def shorthand_line(text):
    shorthand = read_outputs(text)[1]
    return ["Shorthand, not read: {}; name the full path".format(", ".join(shorthand))] if shorthand else []


def output_lines(text):
    """The paths on the plan's `Outputs:` lines, which verify checks after the runs."""
    words = output_words(text)
    if words is None:
        return ["  Outputs: none named (no `Outputs:` line)"]
    return (["  Outputs"] + bullets(words) if words else ["  Outputs: none"]) + [
        "  " + line for line in shorthand_line(text)]


def state_unignored(root):
    """True when Mycelium (`.living/`) shares this git repository and the state folder is not ignored."""
    git = _g("git")
    if not os.path.isdir(os.path.join(root, ".living")) or not git(root, "rev-parse", "--is-inside-work-tree"):
        return False
    return git(root, "check-ignore", "-q", STATE_DIR + "/gate.json") is None


def approval_card(root, text, config, digest, pins, outside, previous, scripts=None, blocks=None, session_id=None,
                  *, load_verify_fn=None, coverage_gaps_fn=None, deadline=None):
    """(the card to show, the parts `card <hash> checks|diff|full` shows on request)."""
    card, details = procedure_card(root, text, config, digest, pins, outside, previous, scripts or {}, blocks or {},
                                   session_id=session_id, load_verify_fn=load_verify_fn,
                                   coverage_gaps_fn=coverage_gaps_fn, deadline=deadline)
    if not card:
        card = "\n".join(["lucid-lab \u00b7 plan ready for approval",
                          "  \u25b6 approve  (or approve plan {})".format(digest), ""]
                         + scope_lines(root, text, config) + pin_lines(pins, outside, previous)
                         + script_lines(root, scripts, config, deadline=deadline) + output_lines(text)
                         + ["  " + line for line in unread_lines(root, text)])
    if state_unignored(root):
        def warn(text_):
            head, _, rest = text_.partition("\n")
            return "\n".join([head, UNIGNORED, rest])
        card = warn(card)
        if details:
            details["full"] = warn(details["full"])
    return card, details


def cut_words(text, limit):
    """`text` shortened to `limit` characters with a closing ellipsis, cut at a space when that keeps at least half
    of the room: `record its path with the init skill` never ends `record its pat`. One long word is cut hard."""
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    if text[limit - 1:limit] != " " and " " in head and len(head.rsplit(" ", 1)[0]) >= limit // 2:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + "\u2026"


def clean(text, limit=CARD_CELL):
    """Plan text made safe to quote: no control or ANSI characters, no markup, no `approve plan`
    phrase (only the card's last line may offer one), one line, shortened."""
    text = " ".join(CONTROL.sub(" ", text).replace("`", "").replace("**", "").split())
    text = APPROVE_WORDS.sub("approve-plan", text)
    return cut_words(text, limit)


def comparison_text(text):
    """Plan text as it is compared between plans: control and ANSI characters become spaces and
    whitespace is collapsed; nothing else is changed and nothing is shortened. clean() is for display."""
    return " ".join(CONTROL.sub(" ", text).split())


def short_runs(root, cell):
    """Absolute paths in a step cell: inside the project, root-relative; outside, the program's name."""
    def fix(match):
        path = match.group(0)
        return path[len(root) + 1:] if path.startswith(root + "/") else os.path.basename(path) or path
    return ABS_PATH.sub(fix, cell)


def first_sentence(text):
    return re.split(r"(?<=[.;])\s", text, maxsplit=1)[0]


def needs_confirm(source):
    """A default or an inherited choice is the agent's, so the card marks it for the user to confirm."""
    return source.lower().startswith(("default", "inherited"))


def source_tag(cell):
    cell = " ".join(CONTROL.sub(" ", cell).replace("`", "").split())
    low = cell.lower()
    if low.startswith("user"):
        return "you"
    if low.startswith(("default", "repo", "inherited")):
        return clean(cell.split(";")[0], 48)
    return clean(cell, 24)


def card_question(text):
    found = QUESTION_LINE.search(text)
    return clean(found.group(1), 200) if found and found.group(1).strip() else "none in the plan"


def objective_text(text):
    """The plan's objective as written, or None without one."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        found = OBJECTIVE_LINE.match(line)
        if found:
            return found.group(1).strip() or next((l.strip() for l in lines[i + 1:] if l.strip()), "")
    return None


def card_goal(text):
    goal = objective_text(text)
    return "none in the plan" if goal is None else clean(goal, 240)


def evidence_flags(text):
    """The Evidence bullets that name a failure or a flag, tagged by how the fact was established."""
    found, inside = [], False
    for line in text.splitlines():
        if EVIDENCE_HEAD.match(line):
            inside = True
            continue
        if not inside:
            continue
        bullet = re.match(r"^\s*[-*]\s+(.*)$", line)
        if not bullet:
            if line.strip() and not line.startswith(" "):
                break
            continue
        body = bullet.group(1)
        if FLAG_WORDS.search(body):
            tag = EVIDENCE_TAG.search(body)
            found.append(clean(EVIDENCE_TAG.sub("", body), 150) + (" [{}]".format(TAG_WORD[tag.group(1)]) if tag else ""))
    return found


def shared_prefix(paths):
    paths = sorted(set(p for p in paths if p and not os.path.isabs(p)))
    if len(paths) < 2:
        return ""
    prefix = os.path.commonpath(paths)
    return prefix if len(prefix) >= CARD_PREFIX else ""


def prose_only(root, text, config, listed):
    """Scripts the plan mentions outside its Step cells (and outside Inputs and Outputs), which approve nothing."""
    table, found = plan_table(text), []
    for word in PATHLIKE.findall(text):
        word = word.rstrip(".,;:").rstrip("/")
        if word.startswith("./"):
            word = word[2:]
        if "/" not in word or not SCRIPT_EXT.search(word) or word in listed:
            continue
        rel = gated_rel(root, root, word, config)
        if rel and rel not in found and not path_in_plan(root, rel, table):
            found.append(rel)
    return found


def names(items, short):
    """The first three paths; with more than one, the folder they share is named once."""
    items = sorted(items)
    base = os.path.commonpath(items) if len(items) > 1 and not any(os.path.isabs(i) for i in items) else ""
    shown = [i[len(base) + 1:] if base and i.startswith(base + "/") else short(i) for i in items[:3]]
    more = ", \u2026 and {} more".format(len(items) - 3) if len(items) > 3 else ""
    lead = " under {}/: ".format(short(base)) if base and all(i.startswith(base + "/") for i in items) else ": "
    return lead + ", ".join(shown) + more


def baseline_plan(root, config, digest, text, paths, outputs):
    """(the newest earlier approval whose plan covers a path this one covers or writes, why not).
    Any age: this is the frozen plan history, not the last 24 hours."""
    approvals = _g("all_approvals")(root, config)
    if approvals is None:
        return None, "time limit"
    table = plan_table(text)
    mine = set(paths) | set(outputs or [])
    for record in approvals:  # an approval of this very text counts: the plan is being shown again
        theirs_table = plan_table(record["plan"])
        theirs = set(plan_grants(root, record["plan"], config)[0]) | set(output_words(record["plan"]) or [])
        if any(path_in_plan(root, p, theirs_table) for p in mine) or any(path_in_plan(root, q, table) for q in theirs):
            return record, ""
    return None, "no earlier approval names these paths"


def row_key(row):
    """What names a plan row across plans: its ID, else its step text."""
    return ("ID", comparison_text(row["id"])) if row["id"] else ("step", comparison_text(row["step"]))


def compare_rows(old, new):
    """How the plan table `new` differs from `old`, by whole cells (nothing shortened): a dict of
    same, changed, added, removed (the old rows' numbers), reordered, columns (the headers differ)
    and cannot (rows whose ID, else step text, is repeated in either table; they are not compared)."""
    def index(rows):
        found, repeated = collections.OrderedDict(), set()
        for row in rows:
            repeated.update([row_key(row)] * (row_key(row) in found))
            found[row_key(row)] = row
        return found, repeated

    before, twice_before = index(old)
    after, twice_after = index(new)
    repeated = twice_before | twice_after
    cells = lambda row: tuple(comparison_text(cell) for cell in row["cells"])
    found = {"same": 0, "changed": 0, "added": 0, "removed": [], "cannot": 0, "kind": "step",
             "columns": [comparison_text(c) for c in old[0]["head"]] != [comparison_text(c) for c in new[0]["head"]]
             if old and new else False}
    for row in new:
        key = row_key(row)
        if key in repeated:
            found["cannot"] += 1
        elif key not in before:
            found["added"] += 1
        else:
            found["same" if cells(row) == cells(before[key]) else "changed"] += 1
    for row in old:
        key = row_key(row)
        if key in repeated:
            found["cannot"] += key not in after  # a repeated row that is gone cannot be matched either
        elif key not in after:
            found["removed"].append(row["num"])
    found["kind"] = "ID" if any(key[0] == "ID" for key in repeated) else "step"
    shared = [key for key in before if key in after and key not in repeated]
    found["reordered"] = shared != [key for key in after if key in before and key not in repeated]
    return found


def plan_blocks(text):
    """The text of each `<!-- validation-bindings ... -->` and `<!-- exact-execution ... -->` block, compared
    as text (the blocks are parsed elsewhere)."""
    return collections.OrderedDict((name, [comparison_text(block) for block in re.findall(
        r"<!--\s*{}\b(.*?)-->".format(name), text, re.DOTALL)]) for name in ("validation-bindings", "exact-execution"))


def recorded_script(root, record, rel, receipts):
    """The pin of `rel` that approval `record` froze, else the script as the newest run under it saw it; None when
    neither exists. `receipts` is a list filled on first use."""
    read_json = _g("read_json")
    state_path = _g("state_path")
    pin = (record.get("scripts") or {}).get(rel) or read_json(
        state_path(root, "script-pins", record["hash"] + ".json"), {}).get(rel)
    if pin:
        return pin
    if not receipts:
        receipts.extend(_g("read_receipts")(root))
    for r in reversed(receipts):
        seen = r.get("script") or {}
        if (seen.get("path") == rel and record["hash"] in (r.get("plans") or []) and not r.get("explore")
                and not seen.get("missing")):
            return seen
    return None


def baseline_lines(root, config, digest, text, paths, outputs, pins, scripts, rows, short, found=None):
    """What is new since the baseline plan, measured by the hook: scripts and inputs by fingerprint,
    the plan by its objective and table rows. Says "no baseline" rather than imply nothing changed.
    `found` is the (record, why) of `baseline_plan`, when the caller already has it."""
    record, why = found or baseline_plan(root, config, digest, text, paths, outputs)
    if record is None:
        return ["Since earlier plans: no baseline ({})".format(why)]
    receipts = []
    recorded = lambda rel: recorded_script(root, record, rel, receipts)

    states = collections.OrderedDict((name, []) for name in ("CHANGED", "NEW", "SAME"))
    for rel, now in sorted(scripts.items()):
        before = recorded(rel)
        states["NEW" if before is None else "SAME" if unchanged(before, now) else "CHANGED"].append(rel)
    lines = ["Since {} (approved {})".format(record["hash"], time.strftime("%Y-%m-%d %H:%M",
                                                                           time.localtime(record.get("approved_at", 0))))]
    lines.append("  scripts  " + (" \u00b7 ".join("{}: {}".format(name, ", ".join(short(r) for r in rels))
                                                  for name, rels in states.items() if rels) or "none pinned"))
    old_pins = record.get("pins") or {}
    pinned = collections.OrderedDict((name, []) for name in ("CHANGED", "NEW"))
    same = 0
    for rel, now in sorted((pins or {}).items()):
        if rel not in old_pins:
            pinned["NEW"].append(rel)
        elif unchanged(old_pins[rel], now):
            same += 1
        else:
            pinned["CHANGED"].append(rel)
    parts = ["{}: {}".format(name, names_plain(rels, short)) for name, rels in pinned.items() if rels]
    gone = sorted(rel for rel in old_pins if rel not in (pins or {}))
    parts += ["REMOVED: " + names_plain(gone, short)] * bool(gone)
    lines.append("  inputs   " + (", ".join(["{} SAME".format(same)] * bool(same) + parts) if same or parts
                                  else "none pinned"))
    before_rows = plan_rows(record["plan"])
    if before_rows is None:
        lines.append("  plan     the earlier plan has no step table")
    else:
        diff = compare_rows(before_rows, rows)
        gone = diff["removed"]
        goals = [None if goal is None else comparison_text(goal) for goal in map(objective_text, (record["plan"], text))]
        lines.append("  plan     objective {} \u00b7 steps: {} same, {} new or changed{}{}{}{}".format(
            "SAME" if goals[0] == goals[1] else "CHANGED",
            diff["same"], diff["added"] + diff["changed"],
            ", {} removed ({})".format(len(gone), ", ".join(gone[:5]) + (", \u2026" if len(gone) > 5 else "")) if gone else "",
            ", order changed" if diff["reordered"] else "", ", columns changed" if diff["columns"] else "",
            "; cannot compare: {} rows with a repeated {}".format(diff["cannot"], diff["kind"]) if diff["cannot"] else ""))
    was, now = output_words(record["plan"]) or [], outputs or []
    moved = ["{}: {}".format(name, names_plain(items, short)) for name, items in
             (("NEW", [w for w in now if w not in was]), ("REMOVED", [w for w in was if w not in now])) if items]
    if moved:
        lines.append("  outputs  " + " \u00b7 ".join(moved))
    was, now = (set(a + b) for a, b in (plan_grants(root, record["plan"], config), plan_grants(root, text, config)))
    moved = ["{}: {}".format(name, names_plain(sorted(items), short)) for name, items in
             (("NEW", now - was), ("REMOVED", was - now)) if items]
    if moved:
        lines.append("  scope    " + " \u00b7 ".join(moved))
    blocks, earlier = plan_blocks(text), plan_blocks(record["plan"])
    states = ["{} {}".format(name, "SAME" if earlier[name] == blocks[name] else "ADDED" if not earlier[name]
                             else "REMOVED" if not blocks[name] else "CHANGED")
              for name in blocks if earlier[name] or blocks[name]]
    if states:
        lines.append("  blocks   " + " \u00b7 ".join(states))
    return lines


def names_plain(items, short):
    shown = [short(item) for item in items[:3]]
    return ", ".join(shown) + (", \u2026 and {} more".format(len(items) - 3) if len(items) > 3 else "")


def fit(line):
    return cut_words(line, CARD_WIDTH)


def lint_gap_applies(gap, names_):
    """A gap tagged `scilintr (R)` or `(Python)` concerns only steps whose code is that language; a step that
    names notebooks or documents (either language), or a gap with no tag, takes it."""
    match = re.match(r"scilintr \((\w+)\)", gap)
    kinds = set("Python" if n.endswith(".py") else "R" if n.endswith((".R", ".r")) else None for n in names_)
    return not match or None in kinds or match.group(1) in kinds


def lint_bullets(root, rows, config, *, load_verify_fn=None, deadline=None):
    """{step number: one-line scilintr verdict} for the planned code each step names, by running verify's
    lint once on all of it: `clean`, `2 open (R002 2)`, or `not checked (...)`, each with `; N approved
    threshold(s)` when a Choice cell the plan approved states the number. Show only, never blocks;
    {} when the plan names no code, `card_lint` is false in gate.json, or the linter cannot be run."""
    if config.get("card_lint", True) is False:
        return {}
    if watchdog.expired(deadline, reserve=1.0):
        return {}
    files = {row["num"]: sorted(p for p in plan_paths_in(root, DONE_MARK.sub("", row["step"]))
                                if p.endswith(LINT_EXT) and os.path.isfile(os.path.join(root, p))) for row in rows}
    every = sorted(set(p for names_ in files.values() for p in names_))
    if not every:
        return {}
    try:
        verify = (load_verify_fn or _g("load_verify"))()
        report = verify.Report()
        seconds = watchdog.remaining(deadline, LINT_SECONDS)
        lint_kwargs = {"seconds": seconds,
                       "choices": [(" ".join((row["step"], row["check"])), row["choice"]) for row in rows]}
        if deadline is not None:
            lint_kwargs["deadline"] = min(time.monotonic() + seconds * 2, deadline - 0.5)
        linted = verify.lint(root, every, report, *_g("lint_tools")(root), **lint_kwargs)
        found, approved = linted["findings"], linted.get("approved", [])
    except Exception:  # ANALYSIS_OK[card-best-effort]: the card still shows the plan; verify lints in full later
        return {}
    gaps = [text for level, text in report.findings if level == "gap"]
    out = {}
    for num, step_names in files.items():
        if not step_names:
            continue
        def of_step(f):
            return re.sub(r"\[code cell \d+\]$", "", f[0]) in step_names
        mine = collections.Counter(f[3] for f in found if of_step(f) and f not in approved)
        agreed = sum(1 for f in approved if of_step(f))
        extra = "; {} approved threshold(s)".format(agreed) if agreed else ""
        unchecked = [g for g in gaps if any("`{}`".format(n) in g or "`{}:".format(n) in g for n in step_names)
                     or (not re.search(r"`[^`]*\.\w+[:`]", g) and lint_gap_applies(g, step_names))]  # no file named: the language's
        if mine:
            out[num] = "{} open ({}){}".format(sum(mine.values()), ", ".join(
                "{} {}".format(r, n) if n > 1 else r for r, n in mine.most_common(3)), extra)
        elif unchecked:
            out[num] = "not checked ({}){}".format(lint_gap_text(unchecked[0]), extra)
        else:
            out[num] = "clean" + extra
    return out


def lint_gap_text(gap):
    """A lint gap as one short clause: its first sentence, and where the way out is. The gap's full text is in the
    verify report; cutting it at a fixed length used to drop the action (`or record its pat`)."""
    text = re.sub(r"^scilintr(?: \(\w+\))? (?:not checked:? ?)?", "", gap)
    first = re.split(r"(?<=\.)\s", text, maxsplit=1)[0]
    return first + (" See init --tools." if "--tools" in text else "")


def lint_summary(lint):
    """The compact card's lint line from {step number: note}: `clean`, or each step's note, with one note shared by
    several steps printed once."""
    notes = collections.OrderedDict((num, value) for num, value in lint.items() if value != "clean")
    if not notes:
        return "clean"
    if len(notes) > 1 and len(set(notes.values())) == 1:
        return "steps {}: {}".format(", ".join(str(num) for num in notes), next(iter(notes.values())))
    return "; ".join("step {}: {}".format(num, value) for num, value in notes.items())


def amendment_card(root, config, digest, text, record, paths, commands, outputs, pins, scripts, rows, short, quote,
                   session_id=None):
    """The change-only card for a plan that adds to an earlier approval and changes nothing else, else None. A
    changed, removed or reordered row, another objective or question, a new or changed input, an edited script,
    a folder or command grant, or other blocks all give the normal card, so the delta never hides a change. A
    baseline that is no longer active in this session (expired, or approved in another session) also gives the
    normal card: "unchanged ... as approved" would otherwise present steps an approval no longer covers."""
    if record is None or record["hash"] == digest:
        return None
    if record.get("approved_at", 0) < time.time() - float(config["approval_hours"]) * 3600:
        return None
    if session_id != record.get("session_id"):
        return None
    before = plan_rows(record["plan"])
    diff = compare_rows(before, rows) if before else None
    if (not diff or not diff["added"] or diff["changed"] or diff["removed"] or diff["reordered"] or diff["columns"]
            or diff["cannot"]):
        return None
    goals = [None if objective_text(t) is None else comparison_text(objective_text(t)) for t in (record["plan"], text)]
    asked = [QUESTION_LINE.search(t) and comparison_text(QUESTION_LINE.search(t).group(1)) for t in (record["plan"], text)]
    if goals[0] != goals[1] or asked[0] != asked[1] or plan_blocks(record["plan"]) != plan_blocks(text):
        return None
    old_pins = record.get("pins") or {}
    if set(old_pins) != set(pins or {}) or any(not unchanged(old_pins[r], now) for r, now in (pins or {}).items()):
        return None
    was_paths, was_commands = plan_grants(root, record["plan"], config)
    added = sorted(set(paths) - set(was_paths))
    was_outputs = output_words(record["plan"]) or []
    if (set(commands) != set(was_commands) or set(was_paths) - set(paths)
            or any(not (SCRIPT_EXT.search(p) or os.path.isfile(os.path.join(root, p))) for p in added)
            or any(word not in (outputs or []) for word in was_outputs)):
        return None
    receipts, same_scripts = [], 0
    for rel, now in sorted(scripts.items()):
        pin = recorded_script(root, record, rel, receipts)
        if pin is not None and not unchanged(pin, now):
            return None
        same_scripts += pin is not None
    keys = set(row_key(r) for r in before)
    new_rows = [r for r in rows if row_key(r) not in keys]
    lines = ["lucid-lab \u00b7 plan {} \u00b7 amendment to {} \u00b7 +{} step{}{}".format(
        digest, record["hash"], len(new_rows), "" if len(new_rows) == 1 else "s",
        ", +{} script{}".format(len(added), "" if len(added) == 1 else "s") if added else "")]
    for rel in added:
        path = os.path.join(root, rel)
        data = script_text(path) if os.path.isfile(path) else None
        lines.append("Adds".ljust(10) + "{}   ({})".format(short(rel), "new, {} lines".format(len(data.splitlines()))
                     if data is not None else "not written yet; pinned at its first run"))
    for row in new_rows:
        is_default = needs_confirm(row["source"])
        who = "  [{}]{}".format(source_tag(row["source"]), "*" if is_default else "") if row["source"].strip() else (
            "*" if is_default else "")
        label = quote(DONE_MARK.sub("", row["choice"]), 120) or quote(clean(row["step"]), 120)
        check = quote(DONE_MARK.sub("", row["check"]), 80)
        lines.append("Row".ljust(10) + "{}  {}{}   check: {}".format(row["num"], label, who, check or "none written"))
    fresh = [w for w in (outputs or []) if w not in was_outputs]
    lines.append("Reads".ljust(10) + ("{} pinned input{}, none new or changed".format(len(old_pins), "" if len(old_pins) == 1 else "s")
                                       if old_pins else "no pinned inputs"))
    lines.append("Writes".ljust(10) + ("new: " + names_plain(fresh, short) if fresh else "nothing new"))
    lines += [fit(line) for line in overlap_lines(overlap_findings(root, text))]
    lines.append("Grant".ljust(10) + ("{}; any arguments; no folder or command grant added".format(
        ", ".join("script {}".format(short(p)) if SCRIPT_EXT.search(p) else "file " + short(p) for p in added))
        if added else "nothing added"))
    lines.append("Unchanged".ljust(10) + "{} step{}, {} script{} pinned, {} input{}, validation and exact-execution "
                 "blocks as approved".format(diff["same"], "" if diff["same"] == 1 else "s", same_scripts,
                                             "" if same_scripts == 1 else "s", len(old_pins), "" if len(old_pins) == 1 else "s"))
    lines.append("More: `card {0} full` (the whole plan's card)".format(digest))
    lines.append("\u25b6 approve amendment {0}  (or approve)".format(digest))
    return "\n".join(fit(line) if not line.startswith("Grant") else line for line in lines)


def coverage_text(rows, blocks):
    """The text of the opt-in `Coverage` row of the compact card: which of the plan's checks are bound to a pinned test and which
    are prose, and how many steps freeze their command. Counted from the parsed plan only; a declared check is not a
    passed check, and a prose check is one nothing runs."""
    bound = sorted(set(check["plan_row"] for check in (blocks.get("validation") or {}).get("checks", [])),
                   key=lambda num: (len(num), num))
    prose = [row["num"] for row in rows if row["check"].strip() and row["num"] not in bound]
    exact = len((blocks.get("execution") or {}).get("steps", []))
    named = lambda nums: " (row{} {})".format("" if len(nums) == 1 else "s", ", ".join(nums)) if nums else ""
    checks = "{} step{} with a bound check{}, {} prose only{}".format(
        len(bound), "" if len(bound) == 1 else "s", named(bound), len(prose), named(prose))
    freeze = "{} exact step{}".format(exact, "" if exact == 1 else "s")
    return checks + " \u00b7 " + freeze + (" \u00b7 any arguments elsewhere" if exact < len(rows) else "")


def prose_check(cell):
    """Whether a Validation cell is a written check: not empty, `none`, `n/a` or `na` once markdown and dashes around it
    are stripped (the test verify's report applies). Only the full card's prose line uses it: the released Coverage row
    still counts every non-empty cell, so a `none` step stays named there."""
    return cell.strip(" -\u2013\u2014*_").lower() not in ("", "none", "n/a", "na")


def coverage_gaps(rows, pins, scripts, blocks):
    """What the card can say, from the parsed plan and the pins alone, was not established before a run:
    (compact items, full items). An input or script pin that is `missing` or `not pinned` is on both cards; any other pin
    weaker than a content hash (size+mtime, folder listing), and Validation prose in a plan with no bindings block, on the
    full card only. Empty means none of these was found, never that the plan is covered."""
    compact, full = [], []
    for what, found in (("input", pins), ("script", scripts)):
        for rel, pin in sorted((found or {}).items()):
            label = method(pin)
            if label != "sha256":
                item = "{} {} ({})".format(what, rel, label)
                full.append(item)
                if label == "missing" or label.startswith("not pinned"):
                    compact.append(item)
    if not (blocks or {}).get("validation"):
        prose = list(dict.fromkeys(row["num"] for row in rows if prose_check(row["check"])))
        if prose:
            full.append("Validation on row{} {} is prose: no validation-bindings check is bound to it".format(
                "" if len(prose) == 1 else "s", names_plain(prose, str)))
    return compact, full


def overlap_findings(root, text):
    """[(severity, kind, input, output, what)] for each way a plan's declared `Outputs:` meet its declared
    `Inputs:`. Names only: no file is read, no pattern is expanded, and a path outside the repository or
    given as a pattern on the input side is left alone. HIGH is one canonical path, REVIEW a folder or
    pattern that could cover an input, INFO an output nested under an input folder. No finding is not a
    safety claim: the code the plan runs can write anywhere."""
    inputs, outputs = read_inputs(text, root)[0] or [], output_words(text) or []
    found = []
    for out in outputs:
        if PATTERN.search(out):
            hit = [w for w in inputs if fnmatch.fnmatch(w, out)]
            if hit:
                found.append(("REVIEW", "pattern", hit[0], out, "the output pattern could match this input"))
            continue
        out_rel = repo_relative(root, root, out)
        for word in inputs:
            in_rel = None if PATTERN.search(word) else repo_relative(root, root, word)
            if out_rel is None or in_rel is None:
                continue
            if in_rel == out_rel:
                alias = word != out
                found.append(("HIGH", "same_path", word, out, "both declarations resolve to the same path" + (
                    " (after resolving `..` or a link)" if alias else "")))
            elif in_rel.startswith(out_rel + "/"):
                found.append(("REVIEW", "folder_contains_input", word, out, "the output folder contains this input"))
            elif out_rel.startswith(in_rel + "/"):
                found.append(("INFO", "nested", word, out, "the output sits inside the input folder"))
    return found[:MAX_PATHS]


def overlap_lines(findings):
    """The full-card block for overlap_findings, one entry per finding; empty without any."""
    lines = []
    for severity, kind, word, out, what in findings:
        lines += ["Data writes  {}: {}".format(severity, what), "  Input:   " + word, "  Output:  " + out,
                  "  Not established: whether the launched code would overwrite it"
                  if kind != "nested" else "  Not a finding of overwrite: only the declared paths were compared"]
    return lines


def overlap_summary(findings):
    """The compact-card line: only HIGH and REVIEW findings count, and never a verdict on safety."""
    counts = collections.Counter(f[0] for f in findings if f[0] != "INFO")
    return ", ".join("{} {}".format(k, counts[k]) for k in ("HIGH", "REVIEW") if counts[k])


def procedure_card(root, text, config, digest, pins, outside, previous, scripts, blocks=None, session_id=None,
                   *, load_verify_fn=None, coverage_gaps_fn=None, deadline=None):
    """The card for a plan whose table has Step and Choice or Validation columns, else None."""
    rows = plan_rows(text)
    if not rows:
        return None, None
    paths, commands = plan_grants(root, text, config)
    outputs = output_words(text)
    reads = sorted(pins) if pins else []
    words = set(plan_inputs(text) or []) | set(outputs or [])
    outside_prose = prose_only(root, text, config, words)
    prefix = shared_prefix(paths + (outputs or []) + reads + outside_prose)

    def short(path):
        if prefix and path == prefix:
            return "P"
        return "P/" + path[len(prefix) + 1:] if prefix and path.startswith(prefix + "/") else path

    def quote(cell, limit=CARD_CELL):
        return clean(prefix and cell.replace(prefix + "/", "P/") or cell, limit)

    pinned_lines, script_changes, script_diff_lines = script_state(root, scripts, config, deadline=deadline)
    changes = pin_changes(pins, previous) + script_changes
    defaults = [row["num"] for row in rows if needs_confirm(row["source"])]
    lines = ["lucid-lab \u00b7 plan {} ready for approval".format(digest)]
    found = baseline_plan(root, config, digest, text, paths, outputs)
    baseline = baseline_lines(root, config, digest, text, paths, outputs, pins, scripts, rows, short, found)
    lines += baseline
    lines += changes
    lines += ["Question   " + card_question(text), "Goal       " + card_goal(text),
              "To confirm: " + ("step " + ", ".join(defaults) if defaults else "none")]
    facts = FACTS_LINE.search(text)
    if facts:
        lines.append(clean(facts.group(0), 160))
    procedure_at = len(lines)
    lint = lint_bullets(root, rows[:CARD_STEPS], config, load_verify_fn=load_verify_fn, deadline=deadline)
    legend = "   (* = a default or inherited choice; confirm it)" if defaults else ""
    lines += ["", "Sequence" + legend]
    for row in rows[:CARD_STEPS]:
        cells = " ".join((row["step"], row["choice"], row["check"]))
        done = "  (agent says: done)" if DONE_MARK.search(cells) else ""
        is_default = needs_confirm(row["source"])
        name = quote(re.sub(r"/?(?:[^\s/]+/)+(?=[\w.-])", "", re.sub(r"^run\s+", "", short_runs(root, DONE_MARK.sub(
            "", row["step"])).replace("`", ""), flags=re.IGNORECASE)), 70)
        head = "{} {} {}{}{}".format("  \u2193" if len(lines) > procedure_at + 2 else "   ", row["num"], name,
                                    "*" if is_default else "", done)
        why = "assumed: " + quote(re.sub(r"^default\s*:?\s*", "", row["source"], flags=re.IGNORECASE)) if is_default else ""
        who = "  [{}]".format(source_tag(row["source"])) if row["source"].strip() and not is_default else ""
        choice, check = (quote(DONE_MARK.sub("", row[key])) for key in ("choice", "check"))
        lines.append(head)
        if choice:
            lines.append("        - choice: " + choice + who)
        if why:
            lines.append("        - " + why)
        if check:
            lines.append("        - check: " + check)
        if row["num"] in lint:
            lines.append("        - lint: " + lint[row["num"]])
    if len(rows) > CARD_STEPS:
        lines.append("\u2026 and {} more steps in the plan above".format(len(rows) - CARD_STEPS))
    steps_end = len(lines)
    flags = evidence_flags(text)
    if flags:
        lines += ["", "From Evidence (flagged)"] + ["  - " + flag for flag in flags[:3]]
        if len(flags) > 3:
            lines.append("  (+{} more flagged in Evidence)".format(len(flags) - 3))
    can_run_at = len(lines) + 1
    execution = (blocks or {}).get("execution")
    lines += ["", "CAN RUN (in full)" + (" \u00b7 " + ("exact where listed below, otherwise broad grant: any arguments"
                                                  if execution else "broad grant: any arguments")
                                         if paths or commands else "")]
    for path in paths:
        if os.path.isfile(os.path.join(root, path)) or SCRIPT_EXT.search(path):
            kind, note = ("script" if SCRIPT_EXT.search(path) else "file"), ("  pinned" if path in scripts else "")
        else:
            kind, note = "folder", "  (every gated file below it)"
        lines.append("  {:<9}{}{}".format(kind, short(path), note))
    lines += ["  {:<9}{}  (any invocation)".format("command", command) for command in commands]
    if not paths and not commands:
        lines.append("  nothing: the plan table names no gated script, folder, or command")
    for step in (execution or {}).get("steps") or []:
        lines.append("  " + clean("exact: row {}: {}   (folder {}{}{})".format(
            step["row"], " ".join(step["argv"]), step["cwd"],
            ", free flags: " + " ".join(step["operational"]) if step["operational"] else "",
            "; env " + " ".join("{}={}".format(k, v) for k, v in sorted(step["env"].items())) if step["env"] else ""),
            1000))
    reads_at = len(lines)
    lines.append("Reads " + ("{} pinned{}".format(len(reads), names(reads, short)) if reads else
                             ("none (no `Inputs:` line)" if pins is None else "none (the `Inputs:` line names no files)")))
    lines.append("Writes " + ("{}{}".format(len(outputs), names(outputs, short)) if outputs else
                              "none named (no `Outputs:` line)"))
    lines += shorthand_line(text)
    lines += unread_lines(root, text)
    if outside:
        lines.append("Outside the repository, not pinned" + names(outside, str))
    if prefix:
        lines.append("P = " + prefix)
    if outside_prose:
        lines.append("Outside the Step column, not authorised" + names(outside_prose, short))
    lines += validation_lines(root, config, text, (blocks or {}).get("validation"))
    cover_at = len(lines)  # the compact card stops copying here; its own short block comes after the Coverage row
    overlaps = overlap_findings(root, text)
    lines += overlap_lines(overlaps)  # full card only; the compact card carries one summary line
    gaps, detail = [], []
    if config.get("card_coverage", True) is True:
        gaps_fn = coverage_gaps_fn or _g("coverage_gaps", coverage_gaps)
        try:
            gaps, detail = gaps_fn(rows, pins, scripts, blocks)
        except Exception as error:  # ANALYSIS_OK[card-best-effort]: the plan stays approvable; the card claims no coverage
            gaps = detail = ["not computed ({})".format(type(error).__name__)]
        if detail:
            lines += ["Not established before running"] + ["  - " + item for item in detail] + [
                "  Out of scope here: whether the science is right, and runs the gate's hooks do not see"]
    diff_at = len(lines)
    if script_diff_lines:
        lines += ["Diff of changed scripts"] + script_diff_lines
    lines.append("\u25b6 approve  (or approve plan {})".format(digest))
    # A grant line and a diff line are never cut: what the gate allows and what changed are shown whole.
    lines = [line if can_run_at <= i < reads_at or i >= diff_at else fit(line) for i, line in enumerate(lines)]
    full = "\n".join(lines)
    checks = ["Checks of plan {}".format(digest)] + ["{:>2}  {}".format(row["num"], quote(DONE_MARK.sub(
        "", row["check"]))) for row in rows if row["check"].strip()]
    details = {"full": full, "checks": "\n".join(checks), "diff": "\n".join(
        ["Diff of changed scripts"] + script_diff_lines) if script_diff_lines else "No script diff on this card."}
    amended = amendment_card(root, config, digest, text, found[0], paths, commands, outputs, pins, scripts, rows,
                             short, quote, session_id=session_id)
    if amended:  # an amendment shows only its delta; the whole card stays behind `card <hash> full`
        return amended, details
    # The compact card: what a researcher checks first (the question, each choice and who made it, the
    # checks), then only what could surprise. A grant broader than named scripts, a changed script or
    # input, flagged Evidence and every warning stay on it; file lists and diffs are behind `card <hash>`.
    def labelled(label, text_):
        body = textwrap.wrap(text_, CARD_WRAP) or [""]
        return [label.ljust(10) + body[0]] + [" " * 10 + more_ for more_ in body[1:]]

    compact = ["lucid-lab \u00b7 plan {} \u00b7 {} step{} \u00b7 ready for approval".format(
        digest, len(rows), "" if len(rows) == 1 else "s")]
    compact += changes
    asked = QUESTION_LINE.search(text)
    if asked and asked.group(1).strip():
        compact += labelled("Question", card_question(text))
    else:
        compact += labelled("Goal" if objective_text(text) is not None else "Question", card_goal(text))
    choices = []
    for row in rows[:CARD_STEPS]:
        is_default = needs_confirm(row["source"])
        done = "  (agent says: done)" if DONE_MARK.search(" ".join((row["step"], row["choice"], row["check"]))) else ""
        said = quote(DONE_MARK.sub("", row["choice"]), 160) or quote(re.sub(
            r"/?(?:[^\s/]+/)+(?=[\w.-])", "", re.sub(r"^run\s+", "", short_runs(root, DONE_MARK.sub("", row["step"])).replace(
                "`", ""), flags=re.IGNORECASE)), 70)
        who = "  [{}]{}".format(source_tag(row["source"]), "*" if is_default else "") if row["source"].strip() else (
            "*" if is_default else "")
        choices.append("{} {}{}{}".format(row["num"], said, who, done))
    if len(rows) > CARD_STEPS:
        choices.append("\u2026 and {} more steps in the plan above".format(len(rows) - CARD_STEPS))
    compact += ["Choices".ljust(10) + choices[0]] + [" " * 10 + line for line in choices[1:]]
    if defaults:
        compact.append("To confirm: step " + ", ".join(defaults) + "  (* = a default or inherited choice)")
    written = [quote(DONE_MARK.sub("", row["check"]), 80) for row in rows if row["check"].strip()]
    compact += labelled("Checks", " \u00b7 ".join(written) if written else "none written in the plan")
    if config.get("card_coverage", True) is True:
        compact += labelled("Coverage", coverage_text(rows, blocks or {}))
        if gaps:
            compact += ["Not established before running"] + ["  - " + item for item in gaps[:3]] + (
                ["  (+{} more: `card {} full`)".format(len(gaps) - 3, digest)] if len(gaps) > 3 else [])
    compact += baseline
    summary = overlap_summary(overlaps)
    if summary:
        compact += labelled("Data writes", "input/output overlap: {} (`card {} full`)".format(summary, digest))
    kinds = collections.Counter(
        ("script" if SCRIPT_EXT.search(path) else "file") if os.path.isfile(os.path.join(root, path)) or SCRIPT_EXT.search(path)
        else "folder" for path in paths)
    broad = bool(kinds["folder"] or commands or execution or not (paths or commands))
    counts = "{} \u00b7 {}".format(
        "reads {} pinned".format(len(reads)) if reads else ("reads none (no `Inputs:` line)" if pins is None else "reads none"),
        "writes {}".format(len(outputs)) if outputs else "writes none named")
    grant_lines = range(0)  # the grant lines are never cut
    if broad:
        grant_lines = range(len(compact), len(compact) + reads_at - can_run_at + 1)
        compact += lines[can_run_at - 1:reads_at] + ["Runs".ljust(10) + counts]
    else:
        grants = ", ".join(filter(None, [
            "{} script{} ({} pinned)".format(kinds["script"], "" if kinds["script"] == 1 else "s",
                                             sum(1 for path in paths if path in scripts)) if kinds["script"] else "",
            "{} file{}".format(kinds["file"], "" if kinds["file"] == 1 else "s") if kinds["file"] else ""]))
        compact.append("Runs".ljust(10) + grants + " \u00b7 any arguments \u00b7 " + counts)
    if lint:
        compact.append(" " * 10 + "lint: " + lint_summary(lint))
    compact += lines[steps_end:can_run_at - 1]
    compact += [line for line in lines[reads_at + 2:cover_at] if broad or not line.startswith("P = ")]
    if script_diff_lines:
        compact.append("{} changed-script diff line(s): `card {} diff`".format(len(script_diff_lines), digest))
    compact.append("More: `card {0} full` (every grant, file and check)".format(digest))
    compact.append("\u25b6 approve  (or approve plan {})".format(digest))
    compact = [line if i in grant_lines else fit(line) for i, line in enumerate(compact)]
    return "\n".join(compact), details


# ---------------------------------------------------------------- freeze cards

def gaps_now(root, digest, *, deadline=None):
    """One line: the gaps and blocks `verify report` finds now, apart from the unfrozen code this freeze settles
    and the linter (not run here). Read-only; "not computed" when it cannot finish in GAPS_SECONDS."""
    import subprocess  # here, not at the top: most prompt hooks never run it
    home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    again = "`verify report {}` after the rerun shows them".format(digest)
    timeout = watchdog.remaining(deadline, GAPS_SECONDS)
    try:
        with open(os.path.join(home, "skills", "verify", "scripts", "verify.py"), "rb") as source:
            done = subprocess.run([sys.executable, "-I", "-", "--plugin-root", home, "--repo", root, "--scilintr",
                                   os.devnull, "report", digest], stdin=source, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=timeout, cwd=root)
    except (OSError, subprocess.SubprocessError) as error:
        return "Gaps now   not computed ({}); {}".format(
            "over {} s".format(GAPS_SECONDS) if isinstance(error, subprocess.TimeoutExpired) else type(error).__name__, again)
    found = [line for line in done.stdout.decode("utf-8", "replace").splitlines() if line.startswith(("- **gap**", "- **block**"))
             and "no approval froze" not in line and "scilintr" not in line]
    blocks = sum(line.startswith("- **block**") for line in found)
    verify_status = _g("VERIFY_STATUS_PREFIX", b"Verify status")
    if done.returncode or not found and verify_status not in done.stdout:
        return "Gaps now   not computed (verify exited {}); {}".format(done.returncode, again)
    return "Gaps now   {} gap{} and {} block{} besides unfrozen code (before any rerun; {})".format(
        len(found) - blocks, "" if len(found) - blocks == 1 else "s", blocks, "" if blocks == 1 else "s", again)


def freeze_state(root, config, record, budget, *, fingerprint_fn=None):
    """(scripts, changed, new, deleted) for a freeze of approval `record`: the pins a freeze would approve (the
    approved pin where the file is unchanged, else the file now), the scripts whose bytes differ from the approved
    pin as (rel, approved pin, pin now), the scripts the approval never pinned, and the deleted ones."""
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    rels = set(record.get("scripts") or {}) | set(_g("read_script_pins")(root, record["hash"]))
    rels |= set(e["rel"] for e in read_repins(root, record["hash"]) if e.get("ts", 0) >= record.get("approved_at", 0))
    scripts, changed, new, deleted = {}, [], [], []
    for rel in sorted(rels):
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            deleted.append(rel)
            continue
        now = fp(path, budget)
        approved = (record.get("scripts") or {}).get(rel)
        if approved is None:  # pinned at a first run, or by a re-pin of a script the plan did not name
            scripts[rel] = now
            new.append(rel)
        elif unchanged(approved, now):
            scripts[rel] = approved
        else:
            scripts[rel] = now
            changed.append((rel, approved, now))
        keep_snapshot(root, rel, scripts[rel])
    return scripts, changed, new, deleted


def freeze_card(root, config, record, scripts, changed, new, deleted, *, deadline=None):
    """The card `freeze <hash>` shows: each changed script's diff with the numbers that moved, the scripts new
    since the approval, what to rerun and what a rerun replaces."""
    digest, plan = record["hash"], record.get("plan") or ""
    journal = collections.defaultdict(list)
    for entry in read_repins(root, digest):
        if entry.get("ts", 0) >= record.get("approved_at", 0):
            journal[entry["rel"]].append(entry["ts"])
    stamp = lambda ts: time.strftime("%m-%d %H:%M", time.localtime(ts))
    lines = ["lucid-lab \u00b7 freeze {} \u00b7 {} script{} changed, {} new since approval {}".format(
        digest, len(changed), "" if len(changed) == 1 else "s", len(new), stamp(record.get("approved_at", 0)))]
    shown, budget_left = 0, FREEZE_DIFF_TOTAL
    for rel, approved, now in changed:
        diff = script_diff(root, rel, approved)
        counts = " +{} -{}".format(*diff_counts(diff)) if diff is not None else " diff not kept"
        times = journal.get(rel) or []
        lines.append("  {:<28}{}{}".format(rel, counts, "   (re-pinned {}x, last {})".format(len(times), stamp(max(times)))
                                           if times else ""))
        if diff is None or len(changed) > FREEZE_MAX_SCRIPTS:
            continue
        body = ["      " + line for line in diff if not line.startswith(("---", "+++"))]
        keep = body[:min(FREEZE_DIFF_LINES, budget_left)]
        lines += keep + (["      \u2026 and {} more diff lines".format(len(body) - len(keep))] if len(body) > len(keep) else [])
        budget_left -= len(keep)
        lines += ["    " + line.strip() if line.strip().startswith("\u26a0") else line for line in number_lines(diff, plan, rel)]
    for rel in new:
        path = os.path.join(root, rel)
        data = script_text(path)
        lines.append("  {:<28} new since approval{}".format(
            rel, ", {} lines".format(len(data.splitlines())) if data is not None else ""))
    if deleted:
        lines.append("  deleted since approval, not pinned: " + ", ".join(deleted))
    rows = plan_rows(plan) or []
    named = [i for i, row in enumerate(rows) if any(
        rel in plan_paths_in(root, DONE_MARK.sub("", row["step"])) for rel in [c[0] for c in changed] + new)]
    if named:
        rerun = rows[named[0]:]
        lines.append("Rerun      step{} {} (step {} names a changed script{})".format(
            "" if len(rerun) == 1 else "s", ", ".join(r["num"] for r in rerun), rows[named[0]]["num"],
            "; later steps may read its outputs" if len(rerun) > 1 else ""))
    elif not rows:
        lines.append("Rerun      every step of the plan (its table has no Step column to say which)")
    else:
        lines.append("Rerun      every step: none names a changed script, so it runs inside a folder or command grant")
    outputs = output_words(plan) or []
    lines += [fit(line) for line in overlap_lines(overlap_findings(root, plan))]
    lines.append("Stale      " + ("declared outputs may be out of date until the rerun: " + names_plain(outputs, str)
                                  if outputs else "the plan declares no outputs"))
    receipts = [r for r in _g("read_receipts")(root) if digest in (r.get("plans") or []) and not r.get("explore")
                and r.get("ts", 0) >= record.get("approved_at", 0)]
    lines.append("Runs       {} under this approval so far".format(len(receipts)))
    lines.append(gaps_now(root, digest, deadline=deadline))
    lines.append("\u25b6 approve  (or approve freeze {})   then: run the plan again, then verify".format(digest))
    return "\n".join(lines)


def freeze_moved(root, config, plan, *, fingerprint_fn=None, deadline=None):
    """The scripts of a pending freeze whose bytes are no longer the ones the card showed."""
    budget = hash_budget(config, deadline=deadline)
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    return [rel for rel, pin in sorted((plan.get("scripts") or {}).items())
            if os.path.isfile(os.path.join(root, rel)) and not unchanged(pin, fp(os.path.join(root, rel), budget))]


def freeze_entry(root, config, digest, *, deadline=None):
    """(a pending entry that approves the freeze of plan `digest`, or None) and the message when none."""
    InvalidApproval = _g("InvalidApproval")
    path = _g("state_path")(root, "approvals", digest + ".json")
    try:
        record = _g("read_approval")(path) if os.path.isfile(path) else None
    except InvalidApproval as error:
        return None, str(error)
    if not record or not record.get("plan"):
        return None, "lucid-lab: no approved plan {}; nothing to freeze.".format(digest)
    budget, cache = hash_budget(config, deadline=deadline), {}
    moved, skipped = changed_pins(root, record.get("pins") or {}, budget, cache)
    if moved:
        return None, ("lucid-lab: inputs pinned by plan {} changed ({}). A freeze covers scripts only: show the "
                      "plan again so the user approves the new pins with `approve`.".format(
                          digest, "; ".join(moved[:3])))
    if record.get("validation"):
        stale = _g("blocks_module")().changes(root, record["validation"])
        if stale:
            return None, ("lucid-lab: a test or expectation file pinned by plan {} changed. A freeze covers "
                          "scripts only: show the plan again.".format(digest))
    scripts, changed, new, deleted = freeze_state(root, config, record, budget)
    if not changed and not new:
        return None, ("lucid-lab: nothing to freeze: the scripts of plan {} are as approved{}.".format(
            digest, " ({} deleted)".format(len(deleted)) if deleted else ""))
    card = freeze_card(root, config, record, scripts, changed, new, deleted, deadline=deadline)
    entry = {"hash": digest, "ts": time.time(), "text": record["plan"], "pins": record.get("pins") or {},
             "scripts": scripts, "ready": True, "freeze": True, "card": {"full": card, "diff": card},
             "schema_version": _g("SCHEMA_VERSION", 1)}
    entry.update((key, record[key]) for key in ("validation", "execution") if record.get(key))
    return entry, card
