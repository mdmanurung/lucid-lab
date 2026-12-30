"""Input fingerprinting and script pinning for the plan-approval gate.

Handles content/listing fingerprints, input pin verification, script snapshots, script diffs,
number-change inspection, and re-pin journaling. `hooks/gate.py` imports and re-exports every
public symbol here so external callers and `mock.patch.object(gate, ...)` keep working.
Stdlib-only.
"""

import collections
import json
import os
import re
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from plantable import covered_scripts, plan_rows
from shellwords import repo_relative
import watchdog

MAX_FOLDER_FILES = 5000
MAX_SNAPSHOT = 256 * 1024  # bytes; a larger script is pinned, but a change shows hashes only
DIFF_LINES = 30  # lines of diff on one approval card
NUMBER = re.compile(r"(?<![\w.])-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

_gate = None


def _bind(gate_module):
    global _gate
    if _gate is None or gate_module.__name__ == "gate":
        _gate = gate_module


def _g(name, default=None):
    mod = sys.modules.get("gate") or _gate
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    if default is not None:
        return default
    import gate as mod
    return getattr(mod, name)


def hash_budget(config, most=None, *, tool_hash_seconds=None, deadline=None):
    """Bytes this hook call may still read to hash files, and when it must stop: `pin_seconds`, or `most`
    seconds when that is shorter. Hooks time out at 10-30 s, and data often sits on a network filesystem."""
    if most is None and tool_hash_seconds is not None:
        most = tool_hash_seconds
    seconds = float(config["pin_seconds"])
    if most is not None:
        seconds = min(seconds, most)
    seconds = watchdog.remaining(deadline, seconds)
    return {"bytes": float(config["pin_hash_mb"]) * 1024 * 1024, "deadline": time.time() + seconds}


# ---------------------------------------------------------------- fingerprints

def sha256(data=b""):
    import hashlib  # here, not at the top: most hook calls never hash
    return hashlib.sha256(data)


def sha256_file(path, deadline=None):
    """The file's sha256, or None if the deadline passes first."""
    digest = sha256()
    import stat
    if not stat.S_ISREG(os.stat(path).st_mode):  # a FIFO or device blocks open() or never ends: not a file to hash
        return None
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            if deadline is not None and time.time() >= deadline:
                return None
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path, budget, pin=None):
    """Fingerprint a file or folder. A file gets a sha256 while the byte and time
    budget last, else size and mtime; given the pin it is compared with, it is
    hashed only if the pin was and the sizes still match. When the budget runs out before such a re-hash,
    the record says so (`unhashed`) and compares by size and mtime in nanoseconds."""
    try:
        info = os.stat(path)
    except OSError:
        return {"missing": True}
    if os.path.isdir(path):
        return folder_fingerprint(path, budget)
    if path.endswith(".ipynb") and info.st_size <= budget["bytes"] and time.time() < budget["deadline"]:
        text = notebook_code(path)  # executing a notebook rewrites its outputs, not its code
        if text is not None:
            return {"size": len(text), "mtime": int(info.st_mtime), "sha256": sha256(text).hexdigest()}
    record = {"size": info.st_size, "mtime": int(info.st_mtime), "mtime_ns": info.st_mtime_ns}
    wanted = pin is None or ("sha256" in pin and pin.get("size") == info.st_size)
    if wanted and info.st_size <= budget["bytes"] and time.time() < budget["deadline"]:
        try:
            digest = sha256_file(path, budget["deadline"])
        except OSError:  # no read permission: the file is real, its content is not pinned
            return {"skipped": "unreadable"}
        if digest:
            record["sha256"] = digest
            budget["bytes"] -= info.st_size
    if pin is not None and wanted and "sha256" not in record:
        record["unhashed"] = "byte limit" if info.st_size > budget["bytes"] else "time limit"
    return record


def notebook_code(path):
    """A notebook's code-cell sources as bytes, or None if it cannot be read as one."""
    try:
        with open(path, encoding="utf-8") as handle:
            cells = json.load(handle)["cells"]
        sources = ["".join(c["source"]) if isinstance(c["source"], list) else c["source"]
                   for c in cells if c.get("cell_type") == "code"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return "\n# ---- cell ----\n".join(sources).encode("utf-8")


def script_text(path):
    """What a script is pinned by: its bytes, or a notebook's code cells. None if unreadable."""
    if path.endswith(".ipynb"):
        text = notebook_code(path)
        if text is not None:
            return text
    try:
        with open(path, "rb") as handle:
            return handle.read(MAX_SNAPSHOT + 1)
    except OSError:
        return None


def folder_fingerprint(path, budget):
    """Names, sizes, and mtimes of the files under a folder; contents are not read.
    Past the deadline the folder is skipped, since a partial listing proves nothing."""
    skipped = {"folder": True, "skipped": "time limit"}
    lines = []
    for folder, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            if time.time() >= budget["deadline"]:
                return skipped
            full = os.path.join(folder, name)
            try:
                info = os.stat(full)
            except OSError:
                continue
            lines.append("{}\t{}\t{}".format(os.path.relpath(full, path), info.st_size, int(info.st_mtime)))
            if len(lines) >= MAX_FOLDER_FILES:
                break
        if len(lines) >= MAX_FOLDER_FILES:
            break
    text = "\n".join(lines).encode("utf-8", "surrogateescape")
    record = {"folder": True, "files": len(lines), "listing_sha256": sha256(text).hexdigest()}
    if len(lines) >= MAX_FOLDER_FILES:
        record["truncated"] = True
    return record


def method(record):
    if record.get("missing"):
        return "missing"
    if record.get("skipped"):
        return "not pinned: " + record["skipped"]
    if record.get("folder"):
        return "folder listing"
    return "sha256" if "sha256" in record else "size+mtime"


def describe(record):
    if record.get("missing"):
        return "missing"
    if record.get("skipped"):
        return "not fingerprinted (" + record["skipped"] + ")"
    if record.get("folder"):
        return "{} files, listing {}".format(record["files"], record["listing_sha256"][:12])
    if "sha256" in record:
        return "sha256 {}".format(record["sha256"][:12])
    return "size {}, mtime {}".format(record["size"], record["mtime"])


def unchanged(pin, now):
    """Whether two fingerprints agree. A skipped one cannot disagree; callers
    that must say so check `skipped` first."""
    if pin.get("skipped") or now.get("skipped"):
        return True
    if pin.get("missing") or now.get("missing"):
        return bool(pin.get("missing")) == bool(now.get("missing"))
    if pin.get("folder") or now.get("folder"):
        return pin.get("listing_sha256") == now.get("listing_sha256")
    if pin.get("size") != now.get("size"):
        return False
    if "sha256" in pin and "sha256" in now:
        return pin["sha256"] == now["sha256"]
    if "mtime_ns" in pin and "mtime_ns" in now:  # pins from before 0.36.3 hold whole seconds only
        return pin["mtime_ns"] == now["mtime_ns"]
    return pin.get("mtime") == now.get("mtime")


# ---------------------------------------------------------------- pinned inputs

def plan_inputs(text):
    """The words on a plan's `Inputs:` lines, or None when it has none; read_inputs says what it could not read."""
    return _g("read_inputs")(text)[0]


def unread_lines(root, text):
    """One line for each `Inputs:` or `Outputs:` entry that could not be read as a literal path (at most
    five of each kind), so the card never lets a fragment stand for the intended file."""
    lines = []
    for label, notes in (("Inputs", _g("read_inputs")(text, root)[1]),
                         ("Outputs", _g("read_outputs_notes")(text)[2])):
        lines += ["{} not read: {}".format(label, note) for note in notes[:5]]
        lines += ["{} not read: \u2026 and {} more".format(label, len(notes) - 5)] * (len(notes) > 5)
    return lines


def pin_inputs(root, text, config, *, fingerprint_fn=None, deadline=None):
    """Return (pins, outside). pins maps repo paths to fingerprints; it is None
    when the plan has no `Inputs:` line. A word without a slash counts only if
    it names an existing file, so prose on the line is skipped. What read_inputs
    could not read as a literal path is pinned as nothing; the card lists it."""
    words = _g("read_inputs")(text, root)[0]
    if words is None:
        return None, []
    budget = hash_budget(config, deadline=deadline)
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    pins, outside = {}, []
    for word in words:
        rel = repo_relative(root, root, word)
        if rel is None:
            if "/" in word:
                outside.append(word)
            continue
        path = os.path.join(root, rel)
        if "/" not in word and not os.path.exists(path):
            continue
        pins[rel] = fp(path, budget)
    return pins, outside


def pin_lines(pins, outside, previous):
    bullets = _g("bullets")
    if pins is None:
        return ["  Inputs pinned: none (no `Inputs:` line)"]
    if pins:
        lines = ["  Inputs pinned"] + bullets("{} ({})".format(rel, method(pin)) for rel, pin in pins.items())
    else:
        lines = ["  Inputs pinned: none (the `Inputs:` line names no files)"]
    if outside:
        lines += ["  Outside the repository, not pinned"] + bullets(outside)
    return lines + pin_changes(pins, previous)


def pin_changes(pins, previous):
    bullets = _g("bullets")
    old = (previous or {}).get("pins") or {}
    changed = [rel for rel, pin in (pins or {}).items() if rel in old and not unchanged(old[rel], pin)]
    return ["  Changed since this plan was last shown"] + bullets(changed) if changed else []


def changed_pins(root, pins, budget, cache, *, fingerprint_fn=None):
    """Return (changes, unchecked) for one approval's pins."""
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    changes, unchecked = [], []
    for rel, pin in pins.items():
        key = (rel, "sha256" in pin, pin.get("size"))
        if key not in cache:
            cache[key] = fp(os.path.join(root, rel), budget, pin)
        now = cache[key]
        if pin.get("skipped") or now.get("skipped"):
            unchecked.append(rel)
        elif not unchanged(pin, now):
            was, is_now = describe(pin), describe(now)
            if was == is_now and "mtime_ns" in pin and "mtime_ns" in now:  # an edit within the same second
                was, is_now = ("{} (+{} ns)".format(d, r["mtime_ns"] % 10 ** 9) for d, r in ((was, pin), (is_now, now)))
            changes.append("{}: {} -> {}".format(rel, was, is_now))
        elif now.get("unhashed"):  # same size and mtime, but its sha256 was not re-read: say so
            unchecked.append(rel)
    return changes, unchecked


# ---------------------------------------------------------------- pinned scripts

def script_pinning(config):
    """(on, notice). Scripts are pinned unless gate.json sets `pin_scripts` to false;
    any other non-boolean value is ignored, with a notice."""
    value = config.get("pin_scripts", True)
    if isinstance(value, bool):
        return value, None
    return True, ('lucid-lab gate: "pin_scripts" in gate.json must be true or false; '
                  "pinning scripts.")


def keep_snapshot(root, rel, pin):
    """Copy a pinned script under its sha256, so a later change can be shown as a diff."""
    digest = pin.get("sha256")
    target = _g("state_path")(root, "scripts", digest or "-")
    if not digest or pin.get("size", 0) > MAX_SNAPSHOT or os.path.exists(target):
        return
    data = script_text(os.path.join(root, rel))
    if data is not None and len(data) <= MAX_SNAPSHOT and sha256(data).hexdigest() == digest:
        # (the file may have changed since it was hashed)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = "{}.{}.{}.tmp".format(target, os.getpid(), os.urandom(4).hex())  # parallel hooks never share one
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, target)


def pin_scripts(root, text, config, *, fingerprint_fn=None, deadline=None):
    """Fingerprint (and snapshot) each existing script the plan covers."""
    budget = hash_budget(config, deadline=deadline)
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    pins = {}
    for rel in covered_scripts(root, text, config):
        pins[rel] = fp(os.path.join(root, rel), budget)
        keep_snapshot(root, rel, pins[rel])
    return pins


def script_diff(root, rel, pin):
    """The diff from a pinned script to the file now, as a list of lines; None when
    the pinned version was not kept (over the size limit, or only size and mtime were pinned)."""
    try:
        with open(_g("state_path")(root, "scripts", pin.get("sha256") or "-"), "rb") as handle:
            old = handle.read()
    except OSError:
        return None
    new = script_text(os.path.join(root, rel))
    if new is None or len(new) > MAX_SNAPSHOT:
        return None
    import difflib  # here, not at the top: most hook calls never diff
    return list(difflib.unified_diff(old.decode("utf-8", "replace").splitlines(),
                                     new.decode("utf-8", "replace").splitlines(),
                                     "pinned", "now", lineterm="", n=0))


def diff_counts(diff):
    return (sum(1 for line in diff if line.startswith("+") and not line.startswith("+++")),
            sum(1 for line in diff if line.startswith("-") and not line.startswith("---")))


def script_change(root, rel, pin, budget, cache, *, fingerprint_fn=None):
    """Return (change, skipped): how a pinned script differs now, as text with its diff size."""
    changes, skipped = changed_pins(root, {rel: pin}, budget, cache, fingerprint_fn=fingerprint_fn)
    if not changes:
        return None, bool(skipped)
    diff = script_diff(root, rel, pin)
    return changes[0] + (" (+{} -{} lines)".format(*diff_counts(diff)) if diff is not None else ""), False


def approved_script(root, approvals, rel):
    """The pin of a script in the newest active approval that has one."""
    read_script_pins = _g("read_script_pins")
    for record in sorted(approvals or [], key=lambda r: r.get("approved_at", 0), reverse=True):
        pin = (record.get("scripts") or {}).get(rel) or read_script_pins(root, record["hash"]).get(rel)
        if pin:
            return pin
    return None


def read_repins(root, digest):
    """The re-pin journal of one plan, oldest first (`repins/<hash>.jsonl`); a line that does not parse is skipped."""
    valid_fingerprint = _g("valid_fingerprint")
    entries = []
    try:
        with open(_g("state_path")(root, "repins", digest + ".jsonl"), encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("rel"), str) and valid_fingerprint(entry.get("pin")):
                    entries.append(entry)
    except OSError:
        pass
    return entries


def current_script_pin(root, record, rel):
    """The pin a run of `rel` is checked against: the newest re-pin made since the approval, else the
    approved (or first-run) pin. The approval and its instance are never rewritten."""
    for entry in reversed(read_repins(root, record["hash"])):
        if entry["rel"] == rel and entry.get("ts", 0) >= record.get("approved_at", 0):
            return entry["pin"]
    return (record.get("scripts") or {}).get(rel) or _g("read_script_pins")(root, record["hash"]).get(rel)


def diff_numbers(diff):
    """(dropped, new, other): the numbers only the removed lines hold, the numbers only the added lines hold, and
    how many changed lines hold neither. A comment-only line is skipped.
    ponytail: a literal scan, so a number in a string or an index counts; a parser per language if that misleads."""
    removed, added, values = collections.Counter(), collections.Counter(), {}
    rows = []
    for line in diff:
        if line[:1] not in "+-" or line.startswith(("---", "+++")) or line[1:].lstrip().startswith(("#", "//")):
            continue
        found = NUMBER.findall(line[1:])
        for text in found:
            values.setdefault(float(text), text)
        (added if line[0] == "+" else removed).update(float(text) for text in found)
        rows.append([float(text) for text in found])
    moved = set((removed - added) + (added - removed))
    other = sum(1 for nums in rows if not any(n in moved for n in nums))
    return ([values[n] for n in sorted(removed - added)], [values[n] for n in sorted(added - removed)], other)


def plan_numbers(text, rel):
    """(the numbers in the plan rows that name the script, else every row; the first such row's number)."""
    rows = plan_rows(text) or []
    named = [r for r in rows if os.path.basename(rel) in " ".join((r["step"], r["choice"]))]
    cells = " ".join(" ".join((r["step"], r["choice"])) for r in (named or rows))
    return set(float(n) for n in NUMBER.findall(cells)), (named[0]["num"] if named else None)


def repin_notice(root, record, rel, old, new):
    """(the notice lines, counts) for one script re-pinned at a run: its size of change, the numbers that moved
    and whether the plan's rows hold them. A pin without a kept snapshot says so instead of guessing."""
    diff = script_diff(root, rel, old)
    head = "lucid-lab: {} re-pinned under plan {}".format(rel, record["hash"])
    if diff is None:
        return [head + " (diff not kept).", "  Runs now use the new version; numeric changes were not checked "
                "(pinned by size and time, or over {} KiB). `freeze {}` shows what it can.".format(
                    MAX_SNAPSHOT // 1024, record["hash"])], None
    added, removed = diff_counts(diff)
    lines = [head + " (+{} -{} lines). Runs now use the new version; `freeze {}` shows the diff.".format(
        added, removed, record["hash"])] + number_lines(diff, record.get("plan") or "", rel)
    return lines, (added, removed)


def number_lines(diff, plan, rel):
    """The lines that say which numbers a script diff moved and whether the plan's rows hold them, then how many
    other lines changed."""
    dropped, fresh, other = diff_numbers(diff)
    lines = []
    if dropped or fresh:
        known, row = plan_numbers(plan, rel)
        said = lambda text: "{}{}".format(text, "" if float(text) in known else " (not in the plan)")
        lines.append("  \u26a0 numbers changed: " + " \u00b7 ".join(filter(None, [
            "dropped " + ", ".join(dropped) if dropped else "", "new " + ", ".join(map(said, fresh)) if fresh else ""])))
        lines.append("  If this is another choice than {} states, say so; the plan is not edited for you.".format(
            "step " + row if row else "the plan"))
    else:
        lines.append("  Numbers: none changed.")
    lines.append("  Other changed lines: {}".format(other or "none"))
    return lines


def repin_scripts(root, repins, budget, session_id, commit=True, *, fingerprint_fn=None):
    """Re-pin the scripts whose edit a run just passed, journal each, and return the notice lines. Called only
    for a run the gate lets through; the journal is append-only, so a verify reading it sees every step.
    When `commit=False`, computes fingerprints and notices read-only and returns `(notes, commit_fn)`."""
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    valid_fingerprint = _g("valid_fingerprint")
    schema_version = _g("SCHEMA_VERSION", 1)
    notes, entries = [], []
    for record, rel, old in repins:
        pin = fp(os.path.join(root, rel), budget)
        if pin.get("missing") or pin.get("skipped") or not valid_fingerprint(pin):
            continue
        lines, counts = repin_notice(root, record, rel, old, pin)
        notes += lines
        entries.append((record, rel, pin, {"ts": time.time(), "hash": record["hash"],
                                           "instance_id": record.get("instance_id"),
                                           "rel": rel, "pin": pin, "old": old.get("sha256"),
                                           "session_id": session_id,
                                           "added": counts and counts[0], "removed": counts and counts[1],
                                           "schema_version": schema_version}))

    def _commit():
        for _record, rel, pin, _entry in entries:
            keep_snapshot(root, rel, pin)
        if entries:
            state_lock = _g("state_lock")
            append_line = _g("append_line")
            state_path = _g("state_path")
            with state_lock(root, "repins"):
                for record, _rel, _pin, entry in entries:
                    append_line(state_path(root, "repins", record["hash"] + ".jsonl"), entry)

    if not commit:
        return notes, _commit
    _commit()
    return notes


def script_lines(root, scripts, config, *, deadline=None):
    """The approval card's script section: what is pinned and what changed since a plan approved it."""
    pinned, changed, diff = script_state(root, scripts, config, deadline=deadline)
    return pinned + changed + diff


def script_state(root, scripts, config, *, fingerprint_fn=None, deadline=None):
    """(pinned lines, changed summary, diff lines) of the scripts section."""
    approvals = _g("active_approvals")(root, config)
    read_script_pins = _g("read_script_pins")
    bullets = _g("bullets")
    fp = fingerprint_fn or _g("fingerprint", fingerprint)
    now_all = dict(scripts or {})
    for record in approvals or []:  # scripts pinned at a first run, still on disk
        for rel in read_script_pins(root, record["hash"]):
            if rel not in now_all and os.path.isfile(os.path.join(root, rel)):
                now_all[rel] = fp(os.path.join(root, rel), hash_budget(config, deadline=deadline))
    if not now_all:
        return [], [], []
    lines = (["  Scripts pinned"] + bullets("{} ({})".format(rel, method(pin))
                                           for rel, pin in scripts.items())) if scripts else []
    changed, diff_text = [], []
    for rel, now in now_all.items():
        old = approved_script(root, approvals, rel)
        if old and not unchanged(old, now):
            diff = script_diff(root, rel, old)
            counts = " (+{} -{} lines)".format(*diff_counts(diff)) if diff is not None else ""
            changed.append("{}: {} -> {}{}".format(rel, describe(old), describe(now), counts))
            diff_text += ["      " + line for line in (diff or []) if not line.startswith(("---", "+++"))]
    after = ["  Scripts changed since last approved"] + bullets(changed) if changed else []
    diff = diff_text[:DIFF_LINES]
    if len(diff_text) > DIFF_LINES:
        diff.append("      \u2026 and {} more diff lines".format(len(diff_text) - DIFF_LINES))
    return lines, after, diff
