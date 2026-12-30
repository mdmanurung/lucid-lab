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
VALUE_FLAGS = {
    "--mode": "mode",
    "--episode": "episode",
    "--drift-from": "drift_from",
    "--figure": "figure",
}


def clean(text):
    flat = " ".join(str(text).replace("\t", " ").replace("\r", " ").replace("\n", " ").split())
    if not flat:
        return flat
    if flat[0] in ("=", "+", "@"):
        return "'" + flat
    if flat[0] == "-" and not NUMERIC_NEG.match(flat):
        return "'" + flat
    return flat


def _find_plugin_hooks():
    """Locate the plugin's `hooks/` directory safely (works both on file execution and stdin)."""
    for env_key in ("LL_PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "PLUGIN_ROOT"):
        root = os.environ.get(env_key)
        if root and os.path.isfile(os.path.join(root, "hooks", "mode.py")):
            return os.path.join(root, "hooks")
    here = globals().get("__file__")
    if isinstance(here, str) and os.path.isfile(here):
        cur = os.path.dirname(os.path.abspath(here))
        while True:
            candidate = os.path.join(cur, "hooks")
            if os.path.isfile(os.path.join(candidate, "mode.py")):
                return candidate
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    return None


def _find_state_root(log_path):
    """Walk up from `log_path`'s directory (or cwd when `log_path` is empty) for `.lucid-lab/gate.json` or `.lucid-lab/mode`."""
    start = os.path.dirname(os.path.abspath(log_path)) if log_path else os.getcwd()
    cur = start
    while True:
        if os.path.isfile(os.path.join(cur, ".lucid-lab", "gate.json")) or os.path.isdir(
            os.path.join(cur, ".lucid-lab", "mode")
        ):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return None


def _resolve_active_mode(log_path):
    """Return `(active_mode, active_ep, unique_session_explore_ep)` from `.lucid-lab/mode`, else `(None, None, None)`."""
    root = _find_state_root(log_path)
    hooks_dir = _find_plugin_hooks()
    if not root or not hooks_dir:
        return None, None, None
    try:
        sys.dont_write_bytecode = True
        if hooks_dir not in sys.path:
            sys.path.insert(0, hooks_dir)
        import mode as mode_mod
        import runtime as runtime_mod
        sid = runtime_mod.resolve_session_id()
        st = mode_mod.resolve(root, sid)
        native_explore = (
            isinstance(st, dict)
            and st.get("mode") == "explore"
            and st.get("source") in ("session", "parent_session", "repo")
        )
        active_mode = "explore" if native_explore else (st.get("mode") if isinstance(st, dict) and st.get("mode") == "mindful" else None)
        active_ep = st.get("episode_id") if native_explore else None
        unique_ep = None
        if active_ep is None and not sid:
            found_eps = set()
            for base in mode_mod._candidate_roots(root):
                mdir = os.path.join(base, ".lucid-lab", "mode")
                if not os.path.isdir(mdir):
                    continue
                for name in sorted(os.listdir(mdir)):
                    if not name.endswith(".json") or name == "repo.json":
                        continue
                    rec = mode_mod._read_json(os.path.join(mdir, name))
                    if (
                        isinstance(rec, dict)
                        and rec.get("mode") == "explore"
                        and isinstance(rec.get("episode_id"), str)
                        and rec["episode_id"].strip()
                    ):
                        found_eps.add(rec["episode_id"].strip())
            if len(found_eps) == 1:
                unique_ep = next(iter(found_eps))
        return active_mode, active_ep, unique_ep
    except Exception:
        return None, None, None


def _parse_args(argv):
    opts = {
        "mode": None,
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
        elif tok == "--pilot":
            opts["pilot"] = True
        elif tok == "--improvised":
            opts["improvised"] = True
        elif tok in VALUE_FLAGS:
            if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
                sys.exit("decision_log: {} requires a value.".format(tok))
            val = argv[i + 1].strip()
            if not val:
                sys.exit("decision_log: {} requires a non-empty value.".format(tok))
            opts[VALUE_FLAGS[tok]] = val.lower() if tok == "--mode" else val
            i += 1
        else:
            matched_eq = None
            for flag, key in VALUE_FLAGS.items():
                if tok.startswith(flag + "="):
                    val = tok.split("=", 1)[1].strip()
                    if not val:
                        sys.exit("decision_log: {} requires a non-empty value.".format(flag))
                    opts[key] = val.lower() if flag == "--mode" else val
                    matched_eq = flag
                    break
            if matched_eq is None:
                if tok.startswith("-") and tok != "-" and not NUMERIC_NEG.match(tok):
                    sys.exit(
                        "decision_log: unknown option {!r}. Use `--` before positional values starting with `-`.".format(
                            tok
                        )
                    )
                pos.append(tok)
        i += 1
    if opts["mode"] is not None and opts["mode"] not in ("mindful", "explore"):
        sys.exit("decision_log: invalid --mode {!r}; expected 'mindful' or 'explore'.".format(opts["mode"]))
    return opts, pos


def _tag_source(source, opts):
    base = source.strip()
    if not base and opts["mode"] == "explore":
        base = "explore-pilot" if opts["pilot"] else "explore-fork"
    elif opts["pilot"] and "pilot" not in base.lower():
        base = ("pilot:" + base) if base else "pilot"
    if opts["improvised"] and not re.search(r"(?:^|:)improvised(?::|$)", base, re.I):
        base = "improvised:" + (base or ("explore" if opts["mode"] == "explore" else "recovery"))
    if opts["drift_from"] and not base.lower().startswith("drift:"):
        base = "drift:" + (base or "agreement")
    return base


def main(argv):
    opts, pos = _parse_args(list(argv))
    if opts is None:
        print("usage: decision_log.py [--mode explore --episode EP] [--pilot] [--improvised] "
              "[--drift-from REF] [--figure PATH] LOG PHASE DECISION WHY EVIDENCE RESULT [PLAN_ROW] [SOURCE]\n")
        print(__doc__.strip())
        return 0
    if pos:
        active_mode, active_ep, unique_explore_ep = _resolve_active_mode(pos[0])
    else:
        active_mode, active_ep, unique_explore_ep = None, None, None
    if opts["mode"] == "explore":
        if not opts["episode"]:
            opts["episode"] = active_ep or unique_explore_ep
    elif opts["mode"] is None:
        if active_mode == "explore" and (len(pos) in (6, 7) or (len(pos) >= 7 and not pos[6].strip())):
            opts["mode"] = "explore"
            opts["episode"] = opts["episode"] or active_ep
        else:
            opts["mode"] = "mindful"
    can_pad = (
        opts["mode"] == "explore"
        or opts["improvised"]
        or bool(opts["drift_from"])
        or (len(pos) >= 2 and pos[1] == "start")
    )
    if can_pad and len(pos) in (6, 7):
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
    if raw_cells[0] != "start" and not raw_cells[5].strip():
        if opts["mode"] == "explore":
            ep = opts["episode"]
            if not ep:
                ep = "session"
                sys.stderr.write(
                    "decision_log: no active explore episode resolved; using 'explore:session' "
                    "(pass --episode EP to link to a specific episode).\n"
                )
            raw_cells[5] = "explore:{}".format(ep)
        elif opts["drift_from"]:
            raw_cells[5] = "drift"
        elif opts["improvised"]:
            raw_cells[5] = "improvised"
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
