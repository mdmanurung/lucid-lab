"""Run: python3.12 tests/test_release_hygiene.py

Release hygiene checks:
1. CITATION.cff contains no non-exempt TODO-* placeholders (only TODO-ORCID and
   TODO-DOI are exempted until supplied by the author).
2. Every Matt Pocock adapted skill and source listed in THIRD_PARTY_NOTICES.md
   carries a matching "Adapted from ... Matt Pocock ... (MIT)" attribution line.
"""

import glob
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXEMPT_TODOS = frozenset({"TODO-ORCID", "TODO-DOI"})
TODO_TOKEN = re.compile(r"\bTODO-[A-Z0-9-]+\b")
ADAPTED_LINE = re.compile(r"Adapted from [^\n]*?(?:Matt Pocock[^\n]*?MIT|MIT[^\n]*?Matt Pocock)[^\n]*")


def read(rel, root=REPO):
    with open(os.path.join(root, rel), encoding="utf-8") as handle:
        return handle.read()


def find_disallowed_citation_todos(text):
    """Return sorted list of TODO-* tokens in CITATION.cff outside EXEMPT_TODOS."""
    found = set(TODO_TOKEN.findall(text))
    return sorted(found - EXEMPT_TODOS)


def parse_pocock_notice_table(notices_text):
    """Return {skill_name: [source_names]} from the Matt Pocock table in THIRD_PARTY_NOTICES.md."""
    section = notices_text.split("## Matt Pocock's skills", 1)[1].split("## ", 1)[0]
    mapping = {}
    for match in re.finditer(r"^\| `([a-z-]+)` \| (.*) \|$", section, re.M):
        skill = match.group(1)
        sources = re.findall(r"`([a-z-]+)`", match.group(2).split("(")[0])
        mapping[skill] = sources
    return mapping


def find_attribution_gaps(root, notice_map):
    """Return (skills_missing_skill_md_header, sources_missing_adapted_line)."""
    missing_headers = []
    missing_sources = []
    for skill, sources in sorted(notice_map.items()):
        skill_md = read(os.path.join("skills", skill, "SKILL.md"), root)
        if not ADAPTED_LINE.search(skill_md):
            missing_headers.append(skill)
        skill_lines = []
        for path in glob.glob(os.path.join(root, "skills", skill, "**", "*"), recursive=True):
            if os.path.isfile(path) and path.endswith((".md", ".sh")) and (os.sep + "tests" + os.sep) not in path:
                with open(path, encoding="utf-8") as handle:
                    skill_lines.extend(ADAPTED_LINE.findall(handle.read()))
        joined = " ".join(skill_lines)
        for src in sources:
            if not re.search(r"(?<![a-z-]){}(?![a-z-])".format(re.escape(src)), joined):
                missing_sources.append((skill, src))
    return missing_headers, missing_sources


class ReleaseHygieneTest(unittest.TestCase):
    def test_citation_has_no_non_exempt_todo_tags(self):
        text = read("CITATION.cff")
        self.assertEqual(find_disallowed_citation_todos(text), [])
        for exempt in sorted(EXEMPT_TODOS):
            self.assertIn(exempt, text)

    def test_planted_non_exempt_todo_is_caught(self):
        planted = read("CITATION.cff") + "\n# TODO-NAME-FORM: pending\n# TODO-LICENSE: pending\n"
        self.assertEqual(find_disallowed_citation_todos(planted), ["TODO-LICENSE", "TODO-NAME-FORM"])

    def test_matt_pocock_attribution_parity(self):
        notice_map = parse_pocock_notice_table(read("THIRD_PARTY_NOTICES.md"))
        self.assertTrue(notice_map)
        missing_headers, missing_sources = find_attribution_gaps(REPO, notice_map)
        self.assertEqual(missing_headers, [], f"SKILL.md missing Matt Pocock attribution: {missing_headers}")
        self.assertEqual(missing_sources, [], f"Adapted sources missing attribution line: {missing_sources}")

    def test_planted_missing_source_is_caught(self):
        notice_map = parse_pocock_notice_table(read("THIRD_PARTY_NOTICES.md"))
        planted = dict(notice_map)
        planted["grill"] = list(planted["grill"]) + ["nonexistent-upstream-skill"]
        _, missing_sources = find_attribution_gaps(REPO, planted)
        self.assertEqual(missing_sources, [("grill", "nonexistent-upstream-skill")])


if __name__ == "__main__":
    unittest.main()
