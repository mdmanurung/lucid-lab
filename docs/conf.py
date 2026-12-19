import json
from pathlib import Path

project = "Lucid Lab"
author = "Mikhael Manurung"
release = json.loads((Path(__file__).resolve().parents[1] /
                      ".claude-plugin/plugin.json").read_text())["version"]
extensions = ["myst_parser", "sphinxcontrib.mermaid", "sphinx.ext.githubpages", "sphinx_design",
              "sphinx_copybutton"]
source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
root_doc = "index"
include_patterns = [
    "index.md",
    "docs/*.md",
    "docs/start/*.md",
    "docs/guides/*.md",
    "docs/concepts/*.md",
    "docs/reference/*.md",
    "docs/reference/skills/*.md",
    "docs/examples/*.md",
]
exclude_patterns = ["docs/_build", "docs/archive", "docs/archive/**"]
myst_heading_anchors = 6
myst_fence_as_directive = ["mermaid"]
myst_enable_extensions = ["colon_fence", "deflist"]
html_theme = "scanpydoc"
html_title = "Lucid Lab"
html_baseurl = "https://mdmanurung.github.io/lucid-lab/"
html_static_path = ["_static"]
html_css_files = ["overviews.css"]
html_extra_path = [
    "examples/track-changes-report.html",
    "examples/analysis-journal.html",
    "examples/analysis-journal-missing.html",
]
