"""Run: python3.12 tests/test_sphinx_site.py

Checks that the Sphinx documentation tree in docs/conf.py has no orphan pages,
no duplicate or broken toctree entries, no out-of-tree relative links (which
cause myst.xref_missing warnings under `sphinx -W`), no heading-level jumps
(myst.header), and no stale `Extra` / `mycelium-extra` branding in user docs.

Standard library only; runs on Python 3.12.
"""

import fnmatch
import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
CONF = ROOT / "docs" / "conf.py"

LINK = re.compile(r"(?<!\!)\[(?:[^\]\[]|\[[^\]]*\])*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
TOCTREE = re.compile(r"```\{toctree\}\n(.*?)\n```", re.DOTALL)


def load_conf():
    spec = importlib.util.spec_from_file_location("lucid_lab_docs_conf", CONF)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def included_docs(conf):
    all_md = sorted(
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("*.md")
        if not any(part.startswith(".") for part in p.relative_to(ROOT).parts)
    )
    inc = set()
    for pat in conf.include_patterns:
        for rel in all_md:
            if fnmatch.fnmatch(rel, pat):
                inc.add(rel)
    for pat in conf.exclude_patterns:
        inc = {rel for rel in inc if not fnmatch.fnmatch(rel, pat) and not rel.startswith(pat.rstrip("/") + "/")}
    return sorted(inc)


def heading_anchors(path):
    found = set()
    counts = {}
    in_code = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith(("```", "~~~")):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if m:
            raw = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m.group(1))
            slug = re.sub(r"[^\w\- ]", "", raw.strip().lower(), flags=re.UNICODE).replace(" ", "-")
            n = counts.get(slug, 0)
            found.add(slug if n == 0 else f"{slug}-{n}")
            counts[slug] = n + 1
    for m in re.finditer(r'<a\s+(?:name|id)="([^"]+)"', path.read_text(encoding="utf-8")):
        found.add(m.group(1))
    return found


class SphinxSiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conf = load_conf()
        cls.docs = included_docs(cls.conf)
        cls.doc_set = set(cls.docs)

    def test_toctree_covers_every_included_doc_once(self):
        seen = []
        broken = []
        for rel in self.docs:
            text = (ROOT / rel).read_text(encoding="utf-8")
            parent = Path(rel).parent
            for block in TOCTREE.findall(text):
                for raw in block.splitlines():
                    line = raw.strip()
                    if not line or line.startswith(":"):
                        continue
                    if re.search(r"<https?://[^>]+>$", line):
                        continue
                    target = line
                    m = re.match(r".*<([^>]+)>$", line)
                    if m:
                        target = m.group(1)
                    if not target.endswith(".md"):
                        target += ".md"
                    resolved = (parent / target).as_posix()
                    norm = Path(resolved)
                    # normalize .. segments
                    parts = []
                    for part in norm.parts:
                        if part == "..":
                            parts.pop()
                        elif part != ".":
                            parts.append(part)
                    rel_target = "/".join(parts)
                    if rel_target not in self.doc_set:
                        broken.append(f"{rel}: {line} -> {rel_target}")
                    else:
                        seen.append(rel_target)
        self.assertEqual(broken, [])
        expected = sorted(self.doc_set - {f"{self.conf.root_doc}.md"})
        duplicates = sorted({d for d in seen if seen.count(d) > 1})
        orphans = sorted(set(expected) - set(seen))
        self.assertEqual(duplicates, [], f"duplicate toctree entries: {duplicates}")
        self.assertEqual(orphans, [], f"orphan docs not in any toctree: {orphans}")

    def test_no_out_of_tree_relative_links_or_heading_jumps(self):
        bad_links = []
        bad_headings = []
        for rel in self.docs:
            path = ROOT / rel
            parent = path.parent
            in_code = False
            prev_level = 0
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip().startswith(("```", "~~~")):
                    in_code = not in_code
                    continue
                if in_code:
                    continue
                hm = re.match(r"^(#{1,6})\s+", line)
                if hm:
                    lvl = len(hm.group(1))
                    if prev_level and lvl > prev_level + 1:
                        bad_headings.append(f"{rel}:{lineno}: H{prev_level}->H{lvl}")
                    prev_level = lvl
                clean = re.sub(r"`[^`]*`", "", line)
                for m in LINK.finditer(clean):
                    target = m.group(1).strip("<>")
                    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#"):
                        continue
                    file_part, _, frag = target.partition("#")
                    resolved = (parent / file_part).resolve()
                    try:
                        rel_target = resolved.relative_to(ROOT).as_posix()
                    except ValueError:
                        bad_links.append(f"{rel}:{lineno}: escapes repo: {target}")
                        continue
                    if rel_target.endswith((".svg", ".png")):
                        if not resolved.is_file():
                            bad_links.append(f"{rel}:{lineno}: missing image {target}")
                    elif rel_target not in self.doc_set:
                        bad_links.append(f"{rel}:{lineno}: out-of-Sphinx relative link {target} ({rel_target})")
                    elif frag and frag not in heading_anchors(resolved):
                        bad_links.append(f"{rel}:{lineno}: missing anchor #{frag} in {rel_target}")
        self.assertEqual(bad_links, [])
        self.assertEqual(bad_headings, [])

    def test_no_stale_extra_branding_in_active_docs(self):
        hits = []
        for rel in ["README.md", *self.docs]:
            if rel == "docs/decisions.md":
                continue
            text = (ROOT / rel).read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), 1):
                if re.search(r"mdmanurung/mycelium-extra|github\.io/mycelium-extra|\bMycelium Extra\b|\bExtra\b", line):
                    hits.append(f"{rel}:{lineno}: {line.strip()}")
        self.assertEqual(hits, [])

    def test_progressive_disclosure_root_toctree(self):
        root_entries = []
        for block in TOCTREE.findall((ROOT / "index.md").read_text(encoding="utf-8")):
            for raw in block.splitlines():
                line = raw.strip()
                if line and not line.startswith(":"):
                    root_entries.append(line)
        self.assertLessEqual(len(root_entries), 15, f"index.md toctree has too many entries: {len(root_entries)}")

    def test_package_lifecycle_stages_and_tips_present(self):
        for rel in (
            "skills/iterate/references/package-lifecycle.md",
            "skills/grill/references/package-plans.md",
            "docs/guides/develop-a-package.md",
        ):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("10.1371/journal.pcbi.1015015", text, rel)
            text_lower = text.lower()
            for marker in (
                "Foundation",
                "Scope",
                "Evidence",
                "Rigor",
                "Delivery",
                "Level 1",
                "Level 2",
                "Level 3",
                "Level 4",
                "Oversight Level A",
                "Oversight Level B",
                "Oversight Level C",
                "experimental",
                "maintained",
                "deprecated",
                "minimum testable",
                "condition-specific",
                "sensitivity",
                "third-party",
            ):
                self.assertIn(marker.lower(), text_lower, f"{rel} missing {marker}")


if __name__ == "__main__":
    unittest.main()
