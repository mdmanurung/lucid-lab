#!/usr/bin/env python3
"""Migrate legacy mycelium and/or mycelium-extra repositories to lucid-lab.

Idempotent, stdlib-only (Python 3.12+):
  1. state_dir     -- move or merge `.mycelium-extra/` into `.lucid-lab/`
  2. artifacts_dir -- move or merge `.mycelium-extra-artifacts/` into `.lucid-lab-artifacts/`
  3. gitignore     -- update `.gitignore` entries and deduplicate lines
  4. records       -- update schema IDs and `.mycelium-extra/` paths in state/config JSON
  5. mycelium      -- run bundled Mycelium migration (without global ~/.claude edits),
                      point `.mycelium/plugin-root` at `<plugin_root>/mycelium`,
                      and rewrite `/mycelium:` / `/mycelium-extra:` skill refs in
                      `CLAUDE.md`, `AGENTS.md`, and `MYCELIUM.md` to `/lucid-lab:<skill>`.
"""

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

_LEGACY_PREFIX = "mycelium-" + "extra"
_LEGACY_DOT_STATE = "." + _LEGACY_PREFIX
_LEGACY_DOT_ARTIFACTS = "." + _LEGACY_PREFIX + "-artifacts"
_LEGACY_SCHEMA_RE = re.compile(r"\b" + re.escape(_LEGACY_PREFIX) + r"\.([a-z0-9_-]+\.v[0-9]+)\b")
_SKILL_CMD_RE = re.compile(r"([/$])(?:" + re.escape(_LEGACY_PREFIX) + r"|mycelium):([a-z][a-z0-9-]*)")

SKILL_REMAP = {
    "analysis-map": "grill",
    "analysis-report": "report",
    "ask-extra": "where",
    "engine-loop": "iterate",
    "focus": "where",
    "glossary": "decision-status",
    "grill-visual": "grill",
    "handoff-resume": "handoff",
    "idea": "ideas",
    "idea-triage": "ideas",
    "improve-structure": "diagnose-result",
    "manuscript-audit": "verify",
    "lifecycle-audit": "verify",
    "package-loop": "iterate",
    "plot-first": "check-first",
    "prototype-analysis": "check-first",
    "questionnaire": "grill",
    "re-pitch": "where",
    "reflect": "harden",
    "repo-setup": "init",
    "research-note": "decision-status",
    "setup-wizard": "init",
    "skill-style": "harden",
    "develop": "harden",
}


def _default_plugin_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _merge_tree(src: Path, dst: Path, dry_run: bool) -> list[str]:
    actions = []
    if not src.exists():
        return actions
    if not dst.exists():
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        actions.append(f"moved {src.name} -> {dst.name}")
        return actions

    for root, _, files in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        if not dry_run:
            target_dir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            sfile = Path(root) / fname
            dfile = target_dir / fname
            if not dfile.exists():
                if not dry_run:
                    shutil.copy2(sfile, dfile)
                actions.append(f"copied {rel / fname}")
            elif sfile.suffix in (".jsonl", ".log"):
                existing = set(dfile.read_text(encoding="utf-8", errors="replace").splitlines())
                extra = [ln for ln in sfile.read_text(encoding="utf-8", errors="replace").splitlines()
                         if ln and ln not in existing]
                if extra and not dry_run:
                    with open(dfile, "a", encoding="utf-8") as fh:
                        for ln in extra:
                            fh.write(ln + "\n")
                    actions.append(f"merged {len(extra)} line(s) into {rel / fname}")
    if not dry_run:
        shutil.rmtree(src)
    actions.append(f"removed {src.name} after merge into {dst.name}")
    return actions


def _rewrite_gitignore(repo: Path, dry_run: bool) -> str:
    gi = repo / ".gitignore"
    if not gi.is_file():
        return "skipped (no .gitignore)"
    raw = gi.read_text(encoding="utf-8")
    out_lines = []
    seen = set()
    for line in raw.splitlines():
        updated = (
            line.replace(_LEGACY_DOT_ARTIFACTS, ".lucid-lab-artifacts")
            .replace(_LEGACY_DOT_STATE, ".lucid-lab")
            .replace("# " + _LEGACY_PREFIX, "# lucid-lab")
        )
        if updated.strip() and updated in seen:
            continue
        seen.add(updated)
        out_lines.append(updated)
    new_text = "\n".join(out_lines) + ("\n" if raw.endswith("\n") else "")
    if new_text == raw:
        return "skipped (already up-to-date)"
    if not dry_run:
        gi.write_text(new_text, encoding="utf-8")
    return "applied"


def _rewrite_records(repo: Path, dry_run: bool, include_provenance: bool) -> dict:
    updated_files = []
    candidates = []
    state_dir = repo / ".lucid-lab"
    if state_dir.is_dir():
        for p in state_dir.rglob("*"):
            if p.is_file() and p.suffix in (".json", ".jsonl", ".md") and "review-packets" not in p.parts:
                candidates.append(p)
    for p in repo.rglob("manuscript_checks.json"):
        if p.is_file() and ".git" not in p.parts:
            candidates.append(p)
    if include_provenance:
        for p in repo.rglob("*"):
            if p.is_file() and "provenance" in p.parts and p.suffix in (".json", ".jsonl"):
                candidates.append(p)

    for path in sorted(set(candidates)):
        try:
            st = path.stat()
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        new = _LEGACY_SCHEMA_RE.sub(r"lucid-lab.\1", raw).replace(_LEGACY_DOT_STATE + "/", ".lucid-lab/")
        if new != raw:
            if not dry_run:
                path.write_text(new, encoding="utf-8")
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            updated_files.append(path.relative_to(repo).as_posix())
    return {"status": "applied" if updated_files else "skipped (already up-to-date)", "files": updated_files}


def _rewrite_guidance_docs(repo: Path, dry_run: bool) -> list[str]:
    changed = []
    for name in ("CLAUDE.md", "AGENTS.md", "MYCELIUM.md"):
        doc = repo / name
        if not doc.is_file():
            continue
        raw = doc.read_text(encoding="utf-8")

        def _repl(match):
            prefix, skill = match.group(1), match.group(2)
            mapped = SKILL_REMAP.get(skill, skill)
            return f"{prefix}lucid-lab:{mapped}"

        new = _SKILL_CMD_RE.sub(_repl, raw).replace(_LEGACY_DOT_STATE, ".lucid-lab")
        if new != raw:
            if not dry_run:
                doc.write_text(new, encoding="utf-8")
            changed.append(name)
    return changed


def _migrate_mycelium(repo: Path, plugin_root: Path, dry_run: bool) -> dict:
    has_mycelium = (
        (repo / ".living").is_dir()
        or (repo / ".mycelium").is_dir()
        or (repo / "MYCELIUM.md").is_file()
    )
    if not has_mycelium:
        return {"status": "skipped (no mycelium repo markers)"}

    scripts_dir = plugin_root / "skills" / "core" / "scripts"
    actions = {}
    if scripts_dir.is_dir():
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import migrate_existing_repos as mer

        actions["reanchor_claude_md"] = mer.reanchor_claude_md(repo, dry_run=dry_run)
        if (repo / ".living").is_dir():
            actions["migrate_entry_headings"] = mer.migrate_entry_headings(repo, dry_run=dry_run)
            actions["repair_active_conventions"] = mer.repair_active_conventions(repo, dry_run=dry_run)
            actions["regen_index"] = mer.regen_index(repo, dry_run=dry_run)

    pointer = repo / ".mycelium" / "plugin-root"
    desired = str(plugin_root)
    current = pointer.read_text(encoding="utf-8").strip() if pointer.is_file() else ""
    if current != desired:
        if not dry_run:
            pointer.parent.mkdir(parents=True, exist_ok=True)
            pointer.write_text(desired + "\n", encoding="utf-8")
        actions["plugin_root_pointer"] = True
    else:
        actions["plugin_root_pointer"] = False

    settings_local = repo / ".claude" / "settings.local.json"
    hook_rewrote = False
    if settings_local.is_file():
        raw_settings = settings_local.read_text(encoding="utf-8")
        updated_settings = re.sub(
            r'[^"\s]*/mycelium/skills/core/hooks/(mycelium-[a-z-]+\.sh)',
            lambda m: str(plugin_root / "skills" / "core" / "hooks" / m.group(1)),
            raw_settings,
        )
        if updated_settings != raw_settings:
            hook_rewrote = True
            if not dry_run:
                settings_local.write_text(updated_settings, encoding="utf-8")
    actions["claude_local_hooks"] = hook_rewrote

    docs_changed = _rewrite_guidance_docs(repo, dry_run=dry_run)
    actions["guidance_docs"] = docs_changed
    applied = any(bool(v) for v in actions.values())
    return {"status": "applied" if applied else "skipped (already up-to-date)", "details": actions}


def migrate_repo(
    repo_path,
    *,
    plugin_root=None,
    dry_run: bool = False,
    include_provenance: bool = False,
) -> dict:
    """Idempotently migrate one mycelium / mycelium-extra repository to lucid-lab."""
    repo = Path(repo_path).resolve()
    root_plugin = Path(plugin_root).resolve() if plugin_root else _default_plugin_root()

    state_actions = _merge_tree(repo / _LEGACY_DOT_STATE, repo / ".lucid-lab", dry_run=dry_run)
    art_actions = _merge_tree(repo / _LEGACY_DOT_ARTIFACTS, repo / ".lucid-lab-artifacts", dry_run=dry_run)
    gi_status = _rewrite_gitignore(repo, dry_run=dry_run)
    rec_result = _rewrite_records(repo, dry_run=dry_run, include_provenance=include_provenance)
    myc_result = _migrate_mycelium(repo, root_plugin, dry_run=dry_run)

    return {
        "repo": str(repo),
        "dry_run": dry_run,
        "steps": {
            "state_dir": state_actions or ["skipped (not present)"],
            "artifacts_dir": art_actions or ["skipped (not present)"],
            "gitignore": gi_status,
            "records": rec_result,
            "mycelium": myc_result,
        },
    }


def _looks_like_target(child: Path) -> bool:
    if not child.is_dir():
        return False
    return any(
        (child / marker).exists()
        for marker in (_LEGACY_DOT_STATE, ".lucid-lab", ".living", ".mycelium", "MYCELIUM.md")
    )


def scan_and_migrate(parent_path, **kwargs) -> list[dict]:
    parent = Path(parent_path).resolve()
    results = []
    if not parent.is_dir():
        return results
    for child in sorted(parent.iterdir()):
        if _looks_like_target(child):
            results.append(migrate_repo(child, **kwargs))
    return results


def main(argv=None) -> int:
    import json as _json

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", "--root", dest="repo", default=".", help="repository root (default: .)")
    ap.add_argument("--scan", help="migrate all child repositories under PARENT_DIR")
    ap.add_argument("--plugin-root", help="path to lucid-lab plugin root")
    ap.add_argument("--include-provenance", action="store_true", help="also rewrite schema IDs in provenance/")
    ap.add_argument("--dry-run", action="store_true", help="show planned changes without writing")
    ap.add_argument("--json", action="store_true", help="emit JSON output")
    args = ap.parse_args(argv)

    kwargs = {
        "plugin_root": args.plugin_root,
        "dry_run": args.dry_run,
        "include_provenance": args.include_provenance,
    }
    if args.scan:
        reports = scan_and_migrate(args.scan, **kwargs)
    else:
        reports = [migrate_repo(args.repo, **kwargs)]

    if args.json:
        print(_json.dumps(reports if args.scan else reports[0], indent=2))
    else:
        for rep in reports:
            print(f"migrate: {rep['repo']}" + (" (dry-run)" if rep["dry_run"] else ""))
            for key, val in rep["steps"].items():
                summary = val["status"] if isinstance(val, dict) else (", ".join(val) if isinstance(val, list) else val)
                print(f"  - {key}: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
