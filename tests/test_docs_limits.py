"""The untraced-forms lists and the Codex hook count in the docs stay in step (RC-03, RC-02).

    python3 tests/test_docs_limits.py

Stdlib only; runs on Python 3.12.
"""

import glob
import importlib.util
import json
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The three long pages that list the forms the gate does not trace.
PAGES = (
    ("docs", "concepts", "not-guaranteed.md"),
    ("docs", "reference", "gate.md"),
    ("docs", "reference", "approval-gate-full.md"),
)

# Forms every page must list. Each was scored with tests/bench/score_gate.py (no --sealed) and gave no deny.
REQUIRED = {"make", "pixi run", "just", "npm run", "at", "batch"}

# Config keys that sit in the clause but are not forms, so they stay out of the comparison.
PAGE_SPECIFIC = {"gated_commands"}

# Forms the gate does deny or does read, so no page may list them as untraced.
FORBIDDEN = {"ipython", "pypy", "run_path"}


def read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as handle:
        return handle.read()


def untraced_items(text):
    """The backticked items of the sentence that lists `make`: the piece between two semicolons or full
    stops that holds the first `make`."""
    flat = " ".join(text.split())
    start = flat.index("`make`")
    head = max(flat.rfind("; ", 0, start), flat.rfind(". ", 0, start), flat.rfind("- ", 0, start))
    tail = [p for p in (flat.find(";", start), flat.find(". ", start)) if p != -1]
    clause = flat[head + 1: min(tail) if tail else len(flat)]
    return set(re.findall(r"`([^`]+)`", clause)) - PAGE_SPECIFIC


def codex_counts(text):
    """(entries, events) named by the sentence 'seven entries on four events' in installation.md."""
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16}
    found = re.search(r"\((\w+) entries on (\w+) events\)", " ".join(text.split()))
    return words[found.group(1)], words[found.group(2)]


def codex_actual(config):
    events = config["hooks"]
    return sum(len(group["hooks"]) for groups in events.values() for group in groups), len(events)


def untraced_span(text):
    """The whole untraced list on a page: the bullet (gate.md), the bullet block (not-guaranteed.md) or
    the 'These are not traced: ...' sentence (approval-gate-full.md)."""
    lines = text.split("\n")
    if "These are not traced:" in text:
        flat = " ".join(text.split())
        return re.search(r"These are not traced:.*?and then run\.", flat).group(0)
    at = next(i for i, line in enumerate(lines) if "`make`" in line)
    first, last = at, at
    if not lines[at].startswith("- Not traced:"):  # a bullet block ends at the blank line
        while first > 0 and lines[first - 1].strip():
            first -= 1
        while last + 1 < len(lines) and lines[last + 1].strip():
            last += 1
    return " ".join(lines[first:last + 1])


def forbidden_in(text):
    """Forbidden forms named anywhere in the page's untraced list."""
    items = re.findall(r"`([^`]+)`", untraced_span(text))
    return {name for name in FORBIDDEN for item in items if name in item}


class UntracedLists(unittest.TestCase):
    def test_pages_agree_and_hold_every_form(self):
        sets = {"/".join(page): untraced_items(read(*page)) for page in PAGES}
        first = next(iter(sets.values()))
        for page in PAGES:
            self.assertFalse(forbidden_in(read(*page)), "/".join(page))
        for name, items in sets.items():
            self.assertEqual(items, first, name)
            self.assertTrue(REQUIRED <= items, "{} lacks {}".format(name, sorted(REQUIRED - items)))

    def test_planted_extra_item_fails(self):
        real = read(*PAGES[1])
        planted = real.replace("`make`, ", "`make`, `ipython`, ", 1)
        self.assertNotEqual(real, planted)
        self.assertNotEqual(untraced_items(planted), untraced_items(read(*PAGES[0])))
        self.assertTrue(forbidden_in(planted))

    def test_forbidden_item_beside_runpy_fails(self):
        for page in PAGES:
            real = read(*page)
            planted = real.replace("`runpy.run_module(...)`", "`run_path` and `runpy.run_module(...)`", 1)
            self.assertNotEqual(real, planted)
            self.assertTrue(forbidden_in(planted), "/".join(page))

    def test_planted_missing_item_fails(self):
        planted = read(*PAGES[0]).replace("`just` or `npm run` task", "`just` task", 1)
        self.assertFalse(REQUIRED <= untraced_items(planted))


class CodexHookCount(unittest.TestCase):
    def test_installation_sentence_matches_codex_json(self):
        with open(os.path.join(REPO, "hooks", "codex.json"), encoding="utf-8") as handle:
            actual = codex_actual(json.load(handle))
        self.assertEqual(codex_counts(read("docs", "installation.md")), actual)

    def test_planted_wrong_count_fails(self):
        planted = read("docs", "installation.md").replace("fourteen entries", "five entries", 1)
        with open(os.path.join(REPO, "hooks", "codex.json"), encoding="utf-8") as handle:
            actual = codex_actual(json.load(handle))
        self.assertNotEqual(codex_counts(planted), actual)


def load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, *parts))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocsMatchTheCode(unittest.TestCase):
    def test_installation_lists_the_ids_the_skill_checker_accepts(self):
        checker = load("skill_contract_check", "skills", "data-contract-check", "scripts", "data_contract_check.py")
        sentence = re.search(r"`data-contract-check` checker accepts the schema ids (.*?)\. ",
                             read("docs", "installation.md")).group(1)
        self.assertEqual(set(re.findall(r"`([^`]+)`", sentence)), set(checker.ACCEPTED_SCHEMAS))

    def test_platform_line_pointers_hold_their_quote(self):
        pointers = re.findall(r'\| `(docs/[^`:]+):(\d+)` \| "([^"]+)"', read("docs", "reference", "platform.md"))
        self.assertTrue(pointers)
        for path, line, quote in pointers:
            self.assertIn(quote, read(*path.split("/")).split("\n")[int(line) - 1], "{}:{}".format(path, line))

    def test_usage_shows_a_focus_command_the_hook_matches(self):
        focus = load("focus_hook", "hooks", "focus.py")
        command = re.search(r"Which analysis this session works on \| `([^`]+)`", read("docs", "usage.md")).group(1)
        self.assertTrue(focus.VERB.match(command.replace("<folder>", "analysis/x")), command)

    def test_notices_name_every_source_without_an_adapted_from_line(self):
        notices = read("THIRD_PARTY_NOTICES.md")
        rows = re.findall(r"^\| `[a-z-]+` \| (.*) \|$", notices, re.MULTILINE)
        sources = {name for row in rows for name in re.findall(r"`([a-z-]+)`", row.split("(")[0])}
        self.assertTrue(sources)
        lines = []
        for path in glob.glob(os.path.join(REPO, "skills", "*", "**", "*"), recursive=True):
            if path.endswith((".md", ".sh")) and os.sep + "tests" + os.sep not in path:
                lines += re.findall(r"Adapted from [^\n]*?(?:MIT|Matt Pocock)[^\n)]*", read(path))
        found = " ".join(lines)
        lacking = {name for name in sources
                   if not re.search(r"(?<![a-z-]){}(?![a-z-])".format(name), found)}
        lacking -= {"wizard"} if "wizard skill template" in found else set()
        sentence = re.search(r"The parts from (.*?) have none\.", notices).group(1)
        self.assertEqual(set(re.findall(r"`([^`]+)`", sentence)), lacking)


if __name__ == "__main__":
    unittest.main()
