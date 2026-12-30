"""List the Mycelium decision entries a task touches, oldest first.

Read-only and stdlib-only; runs on Python 3.12+. Run it from stdin so
Mycelium's hooks do not open the post-action cycle:

    <plugin>/hooks/llpy - --living-dir .living --tag cycombine --term cytovi < decision_threads.py

The script extracts; it does not judge. It never infers that an entry is
current or superseded. `status`, `supersedes`, `scope` and `revisit` are raw
field values; `hints` are status words found in the heading.
"""

import argparse
import io
import json
import os
import re
import sys

HEADING = re.compile(r"^(#{2,3})\s+(.*\S)\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
DATE = re.compile(r"\[?(\d{4}-\d{2}-\d{2})\]?")
POSITIONAL_ID = re.compile(r"\b[DLT]-\d+\b")
# Both **Name**: and **Name:** occur in real logs.
FIELD = re.compile(r"^\*\*([A-Za-z][A-Za-z -]*?)(?:\*\*\s*:|:\*\*)\s*(.*)$")
KEPT_FIELDS = {
    "status": "status",
    "supersedes": "supersedes",
    "superseded by": "superseded_by",
    "scope": "scope",
    "revisit when": "revisit",
    "resolved-by": "resolved_by",
}
HINT_WORDS = re.compile(
    r"\b(confirmed|rejected|reject(?:ion)?|held|shelved|superseded|supersedes?|"
    r"reversed?|overturns?|revisit(?:ed)?|addendum|retired?|archived|"
    r"deprecated|withdrawn|replaced|reopen(?:ed|s)?|wrong)\b",
    re.IGNORECASE,
)
TEMPLATE_STATUS = re.compile(r"\w+\s*\|\s*\w+")
DECISION_TSV_COLUMNS = ("ts", "phase", "decision", "why", "evidence", "result", "plan_row", "source")


def split_heading(text):
    """Return (date, title, positional_ids) for one heading's text."""
    ids = POSITIONAL_ID.findall(text)
    match = DATE.search(text)
    if match is None:
        return None, text, ids
    title = text[match.end():].lstrip(" :—–-")
    prefix = text[:match.start()].strip(" :—–-")
    if prefix and not POSITIONAL_ID.fullmatch(prefix):
        title = prefix + " " + title
    return match.group(1), title or text, ids


def parse_entries(path):
    entries = []
    in_fence = None
    current = None
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            fence = FENCE.match(line)
            if in_fence:
                if fence and fence.group(1)[0] == in_fence[0] and \
                        len(fence.group(1)) >= len(in_fence) and not fence.group(2).strip():
                    in_fence = None
                elif current is not None:
                    current["_body"].append(line)
                continue
            if fence:
                in_fence, fence_line = fence.group(1), number
                continue
            heading = HEADING.match(line)
            if heading:
                date, title, ids = split_heading(heading.group(2))
                current = {
                    "file": os.path.basename(path),
                    "line": number,
                    "level": len(heading.group(1)),
                    "date": date,
                    "title": title,
                    "positional_ids": ids,
                    "tags": [],
                    "hints": sorted({w.lower() for w in HINT_WORDS.findall(title)}),
                    "_body": [],
                }
                entries.append(current)
                continue
            if current is None:
                continue
            current["_body"].append(line)
            field = FIELD.match(line.strip())
            if not field:
                continue
            name, value = field.group(1).strip().lower(), field.group(2).strip()
            if name == "tags":
                current["tags"] = [t.strip().lower() for t in value.split(",") if t.strip()]
            elif name in KEPT_FIELDS:
                if name == "status" and TEMPLATE_STATUS.fullmatch(value):
                    continue
                current.setdefault(KEPT_FIELDS[name], value)
    if in_fence:
        print("gap: {} ends inside a code fence opened at line {}; entries after it are not listed".format(
            os.path.basename(path), fence_line), file=sys.stderr)
    return entries


def parse_decisions_tsv(path):
    """Extract non-`start` drift/improvised/explore rows from an analysis `logs/decisions.tsv`."""
    entries = []
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        lines = handle.read().splitlines()
    if not lines or tuple(lines[0].split("\t")) != DECISION_TSV_COLUMNS:
        print("gap: {} does not start with header {}; skipped".format(
            path, "\t".join(DECISION_TSV_COLUMNS)), file=sys.stderr)
        return entries
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = line.split("\t")
        if len(cells) != len(DECISION_TSV_COLUMNS):
            print("gap: {}:{} has {} cells, expected {}; skipped".format(
                path, number, len(cells), len(DECISION_TSV_COLUMNS)), file=sys.stderr)
            continue
        row = dict(zip(DECISION_TSV_COLUMNS, cells))
        phase = row["phase"].strip()
        if phase.lower() == "start":
            continue
        plan_row = row["plan_row"].strip()
        source = row["source"].strip()
        is_drift = bool(re.match(r"^drift:", source, re.I)) or plan_row.lower() == "drift"
        is_improvised = bool(re.search(r"(?:^|:)improvised(?::|$)", source, re.I)) or plan_row.lower() == "improvised"
        is_explore = plan_row.lower().startswith("explore:") or source.lower().startswith("explore")
        if not (is_drift or is_improvised or is_explore):
            continue
        ts = row["ts"].strip()
        date_match = DATE.search(ts)
        decision = row["decision"].strip()
        why = row["why"].strip()
        evidence = row["evidence"].strip()
        result = row["result"].strip()
        tags = []
        if is_drift:
            tags.append("drift")
        if is_improvised:
            tags.append("improvised")
        if is_explore:
            tags.append("explore")
        entries.append({
            "kind": "decisions_tsv",
            "file": path,
            "line": number,
            "date": date_match.group(1) if date_match else None,
            "ts": ts,
            "phase": phase,
            "title": decision,
            "why": why,
            "evidence": evidence,
            "result": result,
            "plan_row": plan_row,
            "source": source,
            "positional_ids": POSITIONAL_ID.findall(decision + " " + why),
            "tags": tags,
            "hints": sorted({w.lower() for w in HINT_WORDS.findall(decision)}),
            "_body": ["\t".join([ts, phase, decision, why, evidence, result, plan_row, source])],
        })
    return entries


def matches(entry, tags, terms):
    if tags and set(tags) & set(entry["tags"]):
        return True
    text = entry["title"] + "\n" + "".join(entry["_body"])
    return any(re.search(term, text, re.IGNORECASE) for term in terms)


def sort_key(entry):
    # Undated entries sort after dated ones; file position breaks ties.
    return (entry["date"] is None, entry["date"] or "", entry["file"], entry["line"])


def render(entry):
    if entry.get("kind") == "decisions_tsv":
        label = "[{}] {}".format(entry["phase"], entry["title"]) if entry.get("phase") else entry["title"]
        parts = [
            "{}:{}".format(entry["file"], entry["line"]),
            entry["date"] or "undated",
            label,
        ]
        lines = ["  ".join(parts)]
        extras = []
        for key in ("ts", "source", "plan_row", "why", "evidence", "result"):
            if entry.get(key):
                extras.append("{}: {}".format(key, entry[key]))
        if entry["hints"]:
            extras.append("hints: " + ", ".join(entry["hints"]))
        if entry["positional_ids"]:
            extras.append("positional ids (do not resolve): " + ", ".join(entry["positional_ids"]))
        extras.append("tags: " + (", ".join(entry["tags"]) if entry["tags"] else "(none)"))
        lines.extend("    " + extra for extra in extras)
        return "\n".join(lines)
    parts = [
        "{}:{}".format(entry["file"], entry["line"]),
        entry["date"] or "undated",
        "#" * entry["level"] + " " + entry["title"],
    ]
    lines = ["  ".join(parts)]
    extras = []
    for key in ("status", "supersedes", "superseded_by", "scope", "revisit", "resolved_by"):
        if key in entry:
            extras.append("{}: {}".format(key, entry[key]))
    if entry["hints"]:
        extras.append("hints: " + ", ".join(entry["hints"]))
    if entry["positional_ids"]:
        extras.append("positional ids (do not resolve): " + ", ".join(entry["positional_ids"]))
    extras.append("tags: " + (", ".join(entry["tags"]) if entry["tags"] else "(none)"))
    lines.extend("    " + extra for extra in extras)
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--living-dir", default=".living")
    parser.add_argument("--decisions-tsv", action="append", default=[], metavar="PATH",
                        help="analysis logs/decisions.tsv to extract drift/improvised/explore rows from; repeatable")
    parser.add_argument("--tag", action="append", default=[],
                        help="exact tag, case-insensitive; repeatable")
    parser.add_argument("--term", action="append", default=[],
                        help="regex searched in heading and body; repeatable")
    parser.add_argument("--include-learnings", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    for term in args.term:
        try:
            re.compile(term, re.IGNORECASE)
        except re.error as error:
            parser.error("invalid --term regex: {}".format(error))

    names = ["decisions.md"] + (["learnings.md"] if args.include_learnings else [])
    entries = []
    sources_read = 0
    for name in names:
        path = os.path.join(args.living_dir, name)
        if os.path.isfile(path):
            sources_read += 1
            entries.extend(parse_entries(path))
        elif not args.decisions_tsv:
            print("missing: " + path, file=sys.stderr)
    for tsv_path in args.decisions_tsv:
        if os.path.isfile(tsv_path):
            sources_read += 1
            entries.extend(parse_decisions_tsv(tsv_path))
        else:
            print("missing: " + tsv_path, file=sys.stderr)
    if args.decisions_tsv:
        if not sources_read:
            return 1
    elif not entries:
        return 1

    tags = [t.lower() for t in args.tag]
    if tags or args.term:
        selected = [e for e in entries if matches(e, tags, args.term)]
    else:
        selected = entries
    selected.sort(key=sort_key)

    if args.json:
        for entry in selected:
            del entry["_body"]
        json.dump(selected, sys.stdout, indent=1)
        print()
        return 0

    print("{} of {} entries; oldest first. Raw fields only: no status is inferred.".format(
        len(selected), len(entries)))
    for entry in selected:
        print(render(entry))
    return 0


if __name__ == "__main__":
    if sys.stdout.encoding.lower().replace("-", "") != "utf8":  # an ASCII locale on Python 3.6
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, sys.stdout.encoding, "backslashreplace")
    sys.exit(main())
