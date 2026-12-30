"""Append one row to a run's decision log. Stdlib-only; run via `hooks/ll decide` or from stdin:

    <root>/hooks/llpy - LOG PHASE DECISION WHY EVIDENCE RESULT PLAN_ROW SOURCE < decision_log.py
    <root>/hooks/ll decide [--mode explore --episode EP] [--pilot] [--improvised] [--drift-from REF] [--figure PATH] LOG PHASE DECISION WHY EVIDENCE RESULT [PLAN_ROW] [SOURCE]

LOG is `<analysis>/logs/decisions.tsv`. The file starts with the header ts, phase, decision, why, evidence, result,
plan_row, source, and rows are only ever appended: a wrong row gets a later row that supersedes it. PLAN_ROW is the
approved plan's step number (or `explore:<episode_id>` under `--mode explore`), and SOURCE is that row's Source cell
(`user`, `inherited: <path>`, `repo: <path>`, `explore-pilot`, `improvised:...`, `drift:...`). Evidence is a pointer
(a path, `file:line`, `figure:<path>`, or a commit), never prose. PHASE `start` writes the marker row that opens a run.
Tabs and newlines become spaces; leading formula characters (`=`, `+`, `@`, or non-numeric `-`) are prefixed with `'`
while negative numbers stay as written.
"""
import datetime
import os
import re
import sys

COLUMNS = ("ts", "phase", "decision", "why", "evidence", "result", "plan_row", "source")
NUMERIC_NEG = re.compile(r"^-(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


def clean(text):
    flat = " ".join(str(text).replace("\t", " ").replace("\r", " ").replace("\n", " ").split())
    if not flat:
        return flat
    if flat[0] in ("=", "+", "@"):
        return "'" + flat
    if flat[0] == "-" and not NUMERIC_NEG.match(flat):
        return "'" + flat
    return flat


def _parse_args(argv):
    opts = {
        "mode": "mindful",
        "episode": None,
        "pilot": False,
        "improvised": False,
        "drift_from": None,
        "figure": None,
    }
    pos = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            pos.extend(argv[i + 1:])
            break
        if tok in ("-h", "--help"):
            return None, None
        if tok == "--explore":
            opts["mode"] = "explore"
        elif tok == "--mode" and i + 1 < len(argv):
            opts["mode"] = argv[i + 1].strip().lower()
            i += 1
        elif tok.startswith("--mode="):
            opts["mode"] = tok.split("=", 1)[1].strip().lower()
        elif tok == "--episode" and i + 1 < len(argv):
            opts["episode"] = argv[i + 1].strip()
            i += 1
        elif tok.startswith("--episode="):
            opts["episode"] = tok.split("=", 1)[1].strip()
        elif tok == "--pilot":
            opts["pilot"] = True
        elif tok == "--improvised":
            opts["improvised"] = True
        elif tok == "--drift-from" and i + 1 < len(argv):
            opts["drift_from"] = argv[i + 1].strip()
            i += 1
        elif tok.startswith("--drift-from="):
            opts["drift_from"] = tok.split("=", 1)[1].strip()
        elif tok == "--figure" and i + 1 < len(argv):
            opts["figure"] = argv[i + 1].strip()
            i += 1
        elif tok.startswith("--figure="):
            opts["figure"] = tok.split("=", 1)[1].strip()
        else:
            pos.append(tok)
        i += 1
    return opts, pos


def _tag_source(source, opts):
    base = source.strip()
    if not base and opts["mode"] == "explore":
        base = "explore-pilot" if opts["pilot"] else "explore-fork"
    elif opts["pilot"] and "pilot" not in base.lower():
        base = ("pilot:" + base) if base else "pilot"
    if opts["drift_from"] and not base.lower().startswith("drift:"):
        base = "drift:" + (base or "agreement")
    elif opts["improvised"] and not base.lower().startswith("improvised:"):
        base = "improvised:" + (base or ("explore" if opts["mode"] == "explore" else "recovery"))
    return base


def main(argv):
    opts, pos = _parse_args(list(argv))
    if opts is None:
        print("usage: decision_log.py [--mode explore --episode EP] [--pilot] [--improvised] "
              "[--drift-from REF] [--figure PATH] LOG PHASE DECISION WHY EVIDENCE RESULT [PLAN_ROW] [SOURCE]\n")
        print(__doc__.strip())
        return 0
    if opts["mode"] == "explore" and len(pos) in (6, 7):
        pos = pos + [""] * (8 - len(pos))
    if len(pos) != 8:
        sys.exit("decision_log: need 8 arguments: LOG PHASE DECISION WHY EVIDENCE RESULT PLAN_ROW SOURCE "
                 "(use '' for a cell with nothing to say; a `start` row may leave most empty).")
    path = pos[0]
    raw_cells = list(pos[1:])  # phase, decision, why, evidence, result, plan_row, source
    if opts["drift_from"]:
        marker = "[drift from {}]".format(opts["drift_from"])
        raw_cells[2] = "{} {}".format(marker, raw_cells[2]).strip() if raw_cells[2] else marker
    if opts["figure"]:
        fig_ptr = "figure:{}".format(opts["figure"])
        raw_cells[3] = "{}; {}".format(raw_cells[3], fig_ptr) if raw_cells[3] else fig_ptr
    if opts["mode"] == "explore" and raw_cells[0] != "start" and not raw_cells[5].strip():
        ep = opts["episode"] or "session"
        raw_cells[5] = "explore:{}".format(ep)
    if raw_cells[0] != "start":
        raw_cells[6] = _tag_source(raw_cells[6], opts)
    cells = [clean(c) for c in raw_cells]
    if cells[0] != "start" and (not cells[1] or not cells[5]):
        sys.exit("decision_log: a decision row needs a decision and a plan_row. A choice with no approved plan row "
                 "is an unplanned impactful choice: stop and ask the researcher instead of logging it.")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fresh = not os.path.isfile(path) or os.path.getsize(path) == 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(path, "a", encoding="utf-8") as handle:
        if fresh:
            handle.write("\t".join(COLUMNS) + "\n")
        handle.write("\t".join([stamp] + cells) + "\n")
    print("logged " + path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
