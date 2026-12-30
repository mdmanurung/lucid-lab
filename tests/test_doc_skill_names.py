"""Run: python3 tests/test_doc_skill_names.py

User docs name only skills that exist. A `/lucid-lab:<name>` command must be a folder under skills/,
and no retired skill name stands alone in backticks.
"""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Retired names that are not also a mode or a typed word of a current skill (those, e.g. `focus`, may stay).
# `idea-triage` is also a confirm_write.py kind, so lines about that consent are skipped.
RETIRED = ("analysis-map", "analysis-report", "ask-extra", "check-first", "codex-review", "develop", "engine-loop",
           "grill-visual", "handoff-resume", "idea", "idea-triage", "improve-structure", "ingest", "lifecycle-audit",
           "manuscript-audit", "package-loop", "plot-first", "prototype-analysis", "repo-setup", "setup-wizard",
           "skill-style", "transfer")
RETIRED_SPAN = re.compile(r"`(" + "|".join(RETIRED) + r")( [^`]*)?`")
COMMAND = re.compile(r"[/$]lucid-lab:([a-z][a-z0-9-]*)")
# `idea` is also the priority and category value `ideas` writes.
VALUE = re.compile(r"(priority|category) `idea`", re.I)


def doc_files():
    docs = [p for p in (ROOT / "docs").rglob("*.md") if not {"archive", "_build"} & set(p.parts)]
    return docs + [ROOT / "README.md"]


def problems(text):
    found = [m.group(1) for m in COMMAND.finditer(text) if not (ROOT / "skills" / m.group(1) / "SKILL.md").is_file()]
    for line in text.splitlines():
        if not re.search(r"confirm[ _]write", line):
            found += [m.group(1) for m in RETIRED_SPAN.finditer(VALUE.sub("", line))]
    return found


class DocSkillNamesTest(unittest.TestCase):
    def test_user_docs_name_current_skills(self):
        bad = {p.relative_to(ROOT).as_posix(): problems(p.read_text(encoding="utf-8")) for p in doc_files()}
        self.assertEqual({name: found for name, found in bad.items() if found}, {})

    def test_a_planted_retired_name_is_found(self):
        self.assertEqual(problems("run `plot-first`, then /lucid-lab:repo-setup"), ["repo-setup", "plot-first"])


if __name__ == "__main__":
    unittest.main()
