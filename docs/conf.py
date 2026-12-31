import json
from datetime import datetime
from pathlib import Path

project = "Lucid Lab"
author = "Mikhael Manurung"
copyright = f"{datetime.now():%Y}, {author}"
release = json.loads(
    (Path(__file__).resolve().parents[1] / ".claude-plugin/plugin.json").read_text(encoding="utf-8")
)["version"]
repository_url = "https://github.com/mdmanurung/lucid-lab"

extensions = [
    "myst_parser",
    "sphinxcontrib.mermaid",
    "sphinx.ext.githubpages",
    "sphinx_design",
    "sphinx_copybutton",
]
source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
root_doc = "index"
include_patterns = [
    "index.md",
    "docs/*.md",
    "docs/start/*.md",
    "docs/tutorials/*.md",
    "docs/user_guide/*.md",
    "docs/developer/*.md",
    "docs/guides/*.md",
    "docs/concepts/*.md",
    "docs/reference/*.md",
    "docs/reference/skills/*.md",
    "docs/examples/*.md",
]
exclude_patterns = ["docs/_build", "docs/archive", "docs/archive/**"]

myst_heading_anchors = 6
myst_fence_as_directive = ["mermaid"]
myst_enable_extensions = ["colon_fence", "deflist", "html_admonition", "html_image"]

# -- Options for HTML output (scvi-tools 1.3.3 sphinx_book_theme style) ------

html_theme = "sphinx_book_theme"
html_title = project
html_baseurl = "https://mdmanurung.github.io/lucid-lab/"
html_show_sphinx = False
pygments_style = "default"

html_theme_options = {
    "repository_url": repository_url,
    "repository_branch": "main",
    "path_to_docs": "",
    "use_repository_button": True,
    "use_issues_button": True,
    "use_download_button": True,
    "show_toc_level": 2,
    "navigation_with_keys": False,
    "logo": {
        "image_light": "_static/logo-light.svg",
        "image_dark": "_static/logo-dark.svg",
        "alt_text": "Lucid Lab",
    },
}

html_static_path = ["_static"]
html_css_files = ["css/override.css"]
html_extra_path = [
    "examples/track-changes-report.html",
    "examples/analysis-journal.html",
    "examples/analysis-journal-missing.html",
]
