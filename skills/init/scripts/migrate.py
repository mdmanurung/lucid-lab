#!/usr/bin/env python3
"""Migrate legacy mycelium and/or mycelium-extra repositories to lucid-lab.

Idempotent, stdlib-only (Python 3.12+):
  1. state_dir     -- move or merge `.mycelium-extra/` into `.lucid-lab/`
  2. artifacts_dir -- move or merge `.mycelium-extra-artifacts/` into `.lucid-lab-artifacts/`
  3. gitignore     -- update `.gitignore` entries and deduplicate lines
  4. records       -- update schema IDs and `.mycelium-extra/` paths in state/config JSON
  5. mycelium      -- run bundled Mycelium migration (without global ~/.claude edits),
                      point `.mycelium/plugin-root` at the plugin root,
                      and rewrite `/mycelium:` / `/mycelium-extra:` skill refs in
                      `CLAUDE.md`, `AGENTS.md`, and `MYCELIUM.md` to `/lucid-lab:<skill>`.
                      A repository with `.living/` also gets the full backfill of
                      `migrate_existing_repos.migrate_one` (hooks, guidance, state).

A legacy file that differs from its `.lucid-lab/` namesake, or that the gate would
trust in an already gated repository, is left in place and listed.
Exit status: 0 done, 1 something needs you, 2 nothing to migrate at that path.
"""

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
import tomllib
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
    "check-first": "harden",
    "engine-loop": "iterate",
    "focus": "where",
    "glossary": "decision-status",
    "grill-visual": "grill",
    "handoff-resume": "handoff",
    "idea": "ideas",
    "idea-triage": "ideas",
    "improve-structure": "diagnose-result",
    "ingest": "core",
    "manuscript-audit": "verify",
    "package-loop": "iterate",
    "plot-first": "verify",
    "prototype-analysis": "explore",
    "questionnaire": "grill",
    "re-pitch": "where",
    "reflect": "harden",
    "repo-setup": "init",
    "research-note": "decision-status",
    "setup-wizard": "init",
    "skill-style": "harden",
    "transfer": "core",
}

# Skills with no successor: the reference is left as written and listed for the user.
RETIRED_SKILLS = ("codex-review", "develop", "lifecycle-audit")

# State the gate trusts: it grants approval, records a run or names a program to run. In an
# already gated repository it is never merged from a legacy folder, which the gate does not protect.
_GATE_STATE = ("off.json", "goal", "approvals", "approval-instances", "write-consent",
               "review-consent", "explore-grants", "script-pins", "receipts.jsonl", "approvals.jsonl",
               "repins", "pending", "write-pending", "launches", "tools.json")
# Frozen records: their text is hashed or is history, so it is never rewritten.
_FROZEN = ("approvals", "approval-instances", "write-consent", "review-consent", "review-packets",
           "script-pins", "receipts.jsonl", "approvals.jsonl")
_OLD_PLUGINS = ("mycelium", "mycelium-" + "extra")


def _default_plugin_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _rewritten(raw: str) -> str:
    return _LEGACY_SCHEMA_RE.sub(r"lucid-lab.\1", raw).replace(_LEGACY_DOT_STATE + "/", ".lucid-lab/")


def _read(path: Path, rel: Path) -> str:
    """File text as it reads after migration, so a rerun does not see its own rewrite as a clash."""
    raw = path.read_bytes().decode("utf-8", errors="surrogateescape")
    if path.suffix not in (".json", ".jsonl") or set(rel.parts) & set(_FROZEN):
        return raw
    return _rewritten(raw)


def _merge_tree(src: Path, dst: Path, dry_run: bool) -> tuple[list[str], list[str]]:
    """Return (actions, problems). `src` is removed only when there is no problem."""
    actions, problems = [], []
    if not src.exists():
        return actions, problems
    real_src, real_dst = os.path.realpath(src), os.path.realpath(dst)
    if src.is_symlink() and dst.is_dir() and not dst.is_symlink() and real_src == real_dst:
        # a compatibility link to the new folder holds nothing of its own
        if not dry_run:
            src.unlink()
        return [f"removed {src.name}, a link to {dst.name}"], problems
    links = [os.path.realpath(os.path.join(root, n)) for root, dirs, files in os.walk(dst) for n in dirs + files
             if os.path.islink(os.path.join(root, n))]
    if (os.path.commonpath([real_src, real_dst]) in (real_src, real_dst) or (dst.is_symlink() and not dst.exists())
            or any(os.path.commonpath([real_src, link]) == real_src for link in links)):
        # one folder under two names, or one inside the other: a merge would delete the only copy
        problems.append(f"{src.name} and {dst.name} share files through a symlink, or {dst.name} is a dead link; "
                        f"replace the link by hand so that {dst.name} is a real folder holding the files, then run migrate again")
        actions.append(f"kept {src.name}")
        return actions, problems
    if not dst.exists():
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        actions.append(f"moved {src.name} -> {dst.name}")
        return actions, problems

    gated = (dst / "gate.json").is_file()
    for root, _, files in os.walk(src):
        rel = Path(root).relative_to(src)
        target_dir = dst / rel
        for fname in sorted(files):
            sfile = Path(root) / fname
            dfile = target_dir / fname
            name = (rel / fname).as_posix()
            append = dfile.exists() and sfile.suffix in (".jsonl", ".log")
            extra = []
            if append:
                existing = set(_read(dfile, rel / fname).splitlines())
                extra = [ln for ln in _read(sfile, rel / fname).splitlines() if ln and ln not in existing]
                if not extra:
                    continue
            elif dfile.exists() and _read(sfile, rel / fname) == _read(dfile, rel / fname):
                continue
            if gated and (rel / fname).parts[0] in _GATE_STATE:
                problems.append(f"{src.name}/{name}: gate state, not merged into a gated repository")
            elif append:
                if not dry_run:
                    with open(dfile, "a", encoding="utf-8", errors="surrogateescape") as fh:
                        for ln in extra:
                            fh.write(ln + "\n")
                actions.append(f"merged {len(extra)} line(s) into {name}")
            elif dfile.exists():
                problems.append(f"{src.name}/{name}: differs from {dst.name}/{name}")
            else:
                if not dry_run:
                    target_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(sfile, dfile)
                actions.append(f"copied {name}")
    if problems:
        actions.append(f"kept {src.name} ({len(problems)} file(s) need you)")
    else:
        if not dry_run:
            if src.is_symlink():  # rmtree refuses a link; the folder it points at is not ours to delete
                src.unlink()
            else:
                shutil.rmtree(src)
        actions.append(f"removed {src.name} after merge into {dst.name}")
    return actions, problems


def _rewrite_gitignore(repo: Path, dry_run: bool, kept: tuple[str, ...] = ()) -> str:
    """`kept` names legacy folders still on disk: their ignore lines stay."""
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
        keep_old = updated != line and line.strip().strip("/").split("/")[0] in kept
        for item in (line, updated) if keep_old else (updated,):
            if item.strip() and item in seen:
                continue
            seen.add(item)
            out_lines.append(item)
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
            if p.is_file() and p.suffix in (".json", ".jsonl") and not set(p.relative_to(state_dir).parts) & set(_FROZEN):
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
        new = _rewritten(raw)
        if new != raw:
            if not dry_run:
                path.write_text(new, encoding="utf-8")
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            updated_files.append(path.relative_to(repo).as_posix())
    return {"status": "applied" if updated_files else "skipped (already up-to-date)", "files": updated_files}


def _rewrite_guidance_docs(repo: Path, dry_run: bool) -> tuple[list[str], list[str]]:
    changed, retired = [], []
    for name in ("CLAUDE.md", "AGENTS.md", "MYCELIUM.md"):
        doc = repo / name
        if not doc.is_file():
            continue
        raw = doc.read_text(encoding="utf-8")

        def _repl(match):
            prefix, skill = match.group(1), match.group(2)
            if skill in RETIRED_SKILLS:
                retired.append(f"{name}: {match.group(0)} has no successor; edit it by hand")
                return match.group(0)
            mapped = SKILL_REMAP.get(skill, skill)
            return f"{prefix}lucid-lab:{mapped}"

        new = _SKILL_CMD_RE.sub(_repl, raw).replace(_LEGACY_DOT_STATE, ".lucid-lab")
        if new != raw:
            if not dry_run:
                doc.write_text(new, encoding="utf-8")
            changed.append(name)
    return changed, retired


def _stale_hooks(settings: Path, plugin_root: Path) -> list[str]:
    """Hook commands in a project that still run another Mycelium install."""
    try:
        hooks = json.loads(settings.read_text(encoding="utf-8")).get("hooks", {})
        commands = [h.get("command", "") for groups in hooks.values() for g in groups for h in g.get("hooks", [])]
    except (OSError, ValueError, AttributeError, TypeError):
        return []
    old = re.compile(r"/plugins/(?:cache|marketplaces)/(?:lucid-lab|mycelium(?:-extra)?)/|/mycelium/skills/")
    return [f"{settings.parent.name}/{settings.name}: hook still runs another install: {cmd}"
            for cmd in commands
            if "/hooks/mycelium-" in cmd and old.search(cmd) and str(plugin_root) + "/" not in cmd]


def _old_plugin_warnings() -> list[str]:
    """Name a Mycelium plugin that Claude Code or Codex still has installed. Reads only."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")

    def _load(path, parse):
        try:
            data = parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _table(data, key):
        value = data.get(key)
        return value if isinstance(value, dict) else {}

    enabled = _table(_load(claude / "settings.json", json.loads), "enabledPlugins")
    installed = _table(_load(claude / "plugins" / "installed_plugins.json", json.loads), "plugins")
    found = [("claude plugin uninstall", key) for key in sorted(set(installed) | set(enabled))
             if key.split("@")[0] in _OLD_PLUGINS and enabled.get(key) is not False]
    for key, value in sorted(_table(_load(codex / "config.toml", tomllib.loads), "plugins").items()):
        if key.split("@")[0] in _OLD_PLUGINS and not (isinstance(value, dict) and value.get("enabled") is False):
            found.append(("codex plugin remove", key))
    return [f"old plugin {key} is still installed; after migrating every project run: {command} {key}"
            for command, key in found]


def _core_scripts(plugin_root: Path):
    """Import the Mycelium backfill from the plugin, or None when it is not there."""
    scripts_dir = plugin_root / "skills" / "core" / "scripts"
    if not scripts_dir.is_dir():
        return None
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import migrate_existing_repos as mer

    return mer


def _migrate_mycelium(repo: Path, plugin_root: Path, dry_run: bool) -> dict:
    has_mycelium = (
        (repo / ".living").is_dir()
        or (repo / ".mycelium").is_dir()
        or (repo / "MYCELIUM.md").is_file()
    )
    if not has_mycelium:
        return {"status": "skipped (no mycelium repo markers)"}

    mer = _core_scripts(plugin_root)
    actions = {}
    problems = []
    pointer = repo / ".mycelium" / "plugin-root"
    current = pointer.read_text(encoding="utf-8").strip() if pointer.is_file() else ""
    if mer is not None:
        if (repo / ".living").is_dir():
            # the installer reports on stdout, which belongs to our --json output
            with contextlib.redirect_stdout(sys.stderr):
                backfill = mer.migrate_one(repo, dry_run=dry_run)
            for name, status in backfill.items():
                actions[name] = status if status.startswith("applied") else ""
                if status == mer.UNRECOGNIZED_REGISTRY_STATUS:
                    problems.append(f"{mer.ACTIVE_CONVENTIONS_RELATIVE}: unrecognized shape; fix by hand")
        else:
            actions["reanchor_claude_md"] = mer.reanchor_claude_md(repo, dry_run=dry_run)

    pointer = repo / ".mycelium" / "plugin-root"
    desired = str(plugin_root)
    on_disk = pointer.read_text(encoding="utf-8").strip() if pointer.is_file() else ""
    actions["plugin_root_pointer"] = current != desired
    if on_disk != desired:
        if not dry_run:
            pointer.parent.mkdir(parents=True, exist_ok=True)
            pointer.write_text(desired + "\n", encoding="utf-8")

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
    if not dry_run:
        problems += _stale_hooks(settings_local, plugin_root)

    docs_changed, retired = _rewrite_guidance_docs(repo, dry_run=dry_run)
    actions["guidance_docs"] = docs_changed
    applied = any(bool(v) for v in actions.values())
    return {"status": "applied" if applied else "skipped (already up-to-date)", "details": actions,
            "problems": problems, "retired": retired}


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

    report = {"repo": str(repo), "dry_run": dry_run, "steps": {}, "problems": [], "warnings": []}

    # Check the backfill targets first: the merge below cannot be undone.
    try:
        mer = _core_scripts(root_plugin)
        if mer is not None and (repo / ".living").is_dir():
            mer.preflight(repo)
    except (OSError, ValueError) as error:
        report["problems"].append(f"nothing changed: {error}")
        return report

    state_actions, state_problems = _merge_tree(repo / _LEGACY_DOT_STATE, repo / ".lucid-lab", dry_run=dry_run)
    art_actions, art_problems = _merge_tree(
        repo / _LEGACY_DOT_ARTIFACTS, repo / ".lucid-lab-artifacts", dry_run=dry_run)
    report["problems"] += state_problems + art_problems
    kept = tuple(name for name, found in ((_LEGACY_DOT_STATE, state_problems),
                                          (_LEGACY_DOT_ARTIFACTS, art_problems)) if found)
    gi_status = _rewrite_gitignore(repo, dry_run=dry_run, kept=kept)
    rec_result = _rewrite_records(repo, dry_run=dry_run, include_provenance=include_provenance)
    try:
        myc_result = _migrate_mycelium(repo, root_plugin, dry_run=dry_run)
    except (OSError, ValueError) as error:
        myc_result = {"status": "failed"}
        report["problems"].append(f"mycelium migration stopped: {error}; fix it and run migrate again")
    report["problems"] += myc_result.pop("problems", [])
    report["warnings"] += myc_result.pop("retired", [])
    report["steps"] = {
            "state_dir": state_actions or ["skipped (not present)"],
            "artifacts_dir": art_actions or ["skipped (not present)"],
            "gitignore": gi_status,
            "records": rec_result,
            "mycelium": myc_result,
    }
    return report


def _looks_like_target(child: Path) -> bool:
    if not child.is_dir():
        return False
    return any(
        (child / marker).exists()
        for marker in (_LEGACY_DOT_STATE, _LEGACY_DOT_ARTIFACTS, ".lucid-lab", ".lucid-lab-artifacts",
                       ".living", ".mycelium", "MYCELIUM.md")
    )


def _has_legacy_traces(repo: Path, include_provenance: bool) -> bool:
    """A repo with no marker folder can still commit legacy names: a fresh clone, say. Writes nothing."""
    if not repo.is_dir():
        return False
    gi = repo / ".gitignore"
    if gi.is_file() and _LEGACY_PREFIX in gi.read_text(encoding="utf-8", errors="replace"):
        return True
    return bool(_rewrite_records(repo, dry_run=True, include_provenance=include_provenance)["files"])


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
        repo = Path(args.repo)
        found = _looks_like_target(repo) or _has_legacy_traces(repo, args.include_provenance)
        reports = [migrate_repo(repo, **kwargs)] if found else []
    if not reports:
        where = args.scan or args.repo
        print(f"migrate: nothing to migrate at {where} (no legacy names and no Mycelium folders)", file=sys.stderr)
        return 2
    old_plugins = _old_plugin_warnings()
    for report in reports:
        report["warnings"] += old_plugins

    if args.json:
        print(json.dumps(reports if args.scan else reports[0], indent=2))
    else:
        for rep in reports:
            print(f"migrate: {rep['repo']}" + (" (dry-run)" if rep["dry_run"] else ""))
            for key, val in rep["steps"].items():
                summary = val["status"] if isinstance(val, dict) else (", ".join(val) if isinstance(val, list) else val)
                print(f"  - {key}: {summary}")
            for problem in rep["problems"]:
                print(f"  NEEDS YOU: {problem}")
            for warning in rep["warnings"]:
                print(f"  WARNING: {warning}")
    return 1 if any(rep["problems"] for rep in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
