"""Capture ideas exclusively; registry errors leave an idempotent recovery record.

Run from stdin through `<plugin>/hooks/llpy -` with --plugin-root, --root, --helper, --python and --text-file.
Use --recover instead of --text-file to retry pending captures, never plain-edit a registry.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile


HEADER = ("# Todo registry\n\n| Item | Priority | Status | Category | Date | Author | File |\n"
          "|---|---|---|---|---|---|---|\n")


def cell(text):
    return text.replace("|", "&#124;").replace("\r", " ").replace("\n", " ")


def load(note):
    try:
        with open(note, encoding="utf-8") as handle:
            return json.load(handle)
    except ValueError as error:
        raise ValueError("unreadable recovery record {} ({}); inspect it, then fix or remove it".format(note, error))


def lock_path_for(root_real, todo):
    """Place capture lock under <root>/.lucid-lab/locks/ when present, else tempdir keyed by todo path."""
    lucid = os.path.join(root_real, ".lucid-lab")
    if os.path.isdir(lucid) and not os.path.islink(lucid):
        return os.path.join(lucid, "locks", "ideas-capture.lock")
    digest = hashlib.sha256(todo.encode("utf-8")).hexdigest()[:16]
    return os.path.join(os.path.realpath(tempfile.gettempdir()), "ll-capture-{}.lock".format(digest))


def publish(todo, note, runtime, helper, write=None):
    record = load(note)
    name = record["file"]
    if not re.fullmatch(r"[a-z0-9-]+\.md", name):
        raise ValueError("invalid capture recovery filename")
    text = record["text"]
    path = os.path.join(todo, name)
    if not os.path.lexists(path):
        reserve(todo, path, text)
    with open(path, encoding="utf-8") as handle:
        if os.path.islink(path) or handle.read() != text:
            raise ValueError("idea changed; recovery retained for review: " + note)
    registry = os.path.join(todo, "TODO_REGISTRY.md")
    if os.path.islink(registry):
        raise ValueError("symlinked registry refused; recovery retained: " + note)
    if not os.path.lexists(registry):
        reserve(todo, registry, HEADER)
    result = subprocess.run([runtime, helper, registry, record["key"], record["row"], "--key-column", "7"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
    if result.returncode:
        err = (result.stderr or b"").decode("utf-8", errors="replace").strip()
        out = (result.stdout or b"").decode("utf-8", errors="replace").strip()
        detail = err or out
        if err and out and out not in err:
            detail = err + " | " + out
        detail = " ".join(detail.split())[:300]
        msg = "registry publication failed (exit {}); idea and recovery record retained: {}".format(
            result.returncode, note)
        if detail:
            msg += " ({})".format(detail)
        raise ValueError(msg)
    try:
        os.unlink(note)
    except FileNotFoundError:
        pass
    return name


def reserve(todo, path, text):
    fd, stage = tempfile.mkstemp(prefix=".idea-text-", dir=todo)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(stage, path)  # Exclusive publication of a complete file.
    finally:
        os.unlink(stage)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin-root", default=None)
    parser.add_argument("--root", "--repo", dest="root", default=os.getcwd())
    parser.add_argument("--helper", default=None)
    parser.add_argument("--python", default=sys.executable)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text-file")
    source.add_argument("--recover", action="store_true")
    parser.add_argument("--context", default="")
    args = parser.parse_args(argv)
    if not args.plugin_root:
        for key in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT"):
            if os.environ.get(key):
                args.plugin_root = os.environ[key]
                break
        else:
            here = globals().get("__file__")
            if isinstance(here, str) and os.path.isfile(here):
                args.plugin_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(here)))))
            else:
                print("capture: --plugin-root is required when running from stdin without "
                      "LL_PLUGIN_ROOT / CLAUDE_PLUGIN_ROOT / PLUGIN_ROOT (or run via hooks/ll ideas)",
                      file=sys.stderr)
                return 1
    hooks_dir = os.path.join(args.plugin_root, "hooks")
    if not os.path.isfile(os.path.join(hooks_dir, "stateio.py")):
        print("capture: invalid --plugin-root {!r} (missing hooks/stateio.py); pass --plugin-root <plugin> or run via hooks/ll ideas".format(
            args.plugin_root), file=sys.stderr)
        return 1
    if not args.helper:
        args.helper = os.path.join(args.plugin_root, "skills", "core", "scripts", "upsert_table_row.py")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    from stateio import atomic, locked, write, command
    root_real = os.path.realpath(args.root)
    todo = os.path.join(root_real, "todo")
    try:
        if os.path.realpath(todo) != todo:
            raise ValueError("symlinked todo directory refused")
        os.makedirs(todo, exist_ok=True)
        with locked(lock_path_for(root_real, todo)):
            if args.recover:
                notes = []
                for name in sorted(os.listdir(todo)):
                    if name.startswith(".capture-") and name.endswith(".json"):
                        path = os.path.join(todo, name)
                        if not load(path).get("published"):
                            notes.append(path)
            else:
                with open(args.text_file, encoding="utf-8") as handle:
                    idea = handle.read()
                if not idea.strip():
                    raise ValueError("idea text is empty")
                title = " ".join(idea.split()[:8])[:200]  # one huge token must not overflow argv
                # Bounded: one long token (a sequence, a URL) must not exceed the filename limit.
                slug = re.sub(r"[^a-z0-9]+", "-", title.lower())[:60].strip("-") or "idea"
                reserved = set()
                for pending in os.listdir(todo):
                    if pending.startswith(".capture-") and pending.endswith(".json"):
                        reserved.add(load(os.path.join(todo, pending))["file"])
                name, counter = slug + ".md", 2
                while name in reserved or os.path.lexists(os.path.join(todo, name)):
                    name = "{}-{}.md".format(slug, counter)
                    counter += 1
                date = datetime.date.today().isoformat()
                author = command(args.root, ["git", "config", "user.name"]) or "unknown"
                context = args.context or (command(args.root, ["git", "branch", "--show-current"]) or "unknown branch")
                key = "[{}]({})".format(name, name)
                row = "| {} | idea | open | idea | {} | {} | {} |".format(cell(title), date, cell(author), key)
                text = ("# {}\n\n| Field | Value |\n|---|---|\n| **Date** | {} |\n| **Author** | {} |\n"
                        "| **Priority** | idea |\n| **Status** | open |\n| **Category** | idea |\n\n"
                        "## Description\n\n{}\n\n## Notes\n\n{}\n").format(title, date, cell(author), idea, context)
                # Record before publication so an interrupted capture retains the exact user text.
                fd, note = tempfile.mkstemp(prefix=".capture-", suffix=".json", dir=todo)
                os.close(fd)
                write(note, {"file": name, "text": text, "key": key, "row": row, "published": False})
                notes = [note]
            todo_mycelium = os.path.join(todo, ".mycelium")
            had_mycelium = os.path.lexists(todo_mycelium)
            try:
                for note in notes:
                    print("Parked: todo/" + publish(todo, note, args.python, args.helper, write))
            finally:
                if not had_mycelium and os.path.isdir(todo_mycelium) and not os.path.islink(todo_mycelium):
                    shutil.rmtree(todo_mycelium, ignore_errors=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print("capture: " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
