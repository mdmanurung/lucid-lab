"""Check a plan's data assumptions against a sample-level table, read-only.

The one data-contract checker: `skills/core/scripts/data_contract_check.py` is a
shim that runs this file. Adapted in turn between mycelium-extra and Mycelium,
Copyright (c) 2024 Mycelium Contributors and (c) 2026 Mikhael Manurung, MIT
License.

Stdlib only; h5py is optional, for the `obs` of an `.h5ad` file. It runs from a
file or from stdin, so it must stay one self-contained file:

    <plugin>/hooks/llpy - --contract /tmp/contract.json < data_contract_check.py

The contract states what the plan assumes; this script decides what blocks.
A failed assumption blocks, and the contract cannot downgrade it. A table is
CSV, TSV (.tsv, .tab, .txt), or the `obs` of an `.h5ad` file; h5ad is read
through h5py when it is importable, and is a gap (never a pass) when it is not.
Any other format, or bytes that are not UTF-8, is a gap; a row with more fields
than the header, a repeated header, or a quote that never closes, blocks. Exit
codes: 0 clean or warnings only, 2 blocking, 3 a gap and nothing blocking, 1
usage or input error. `--result-json PATH` also writes a machine-readable result
(contract and table identities, each check's status and message, the exit code,
and whether each check could run at all). `--ledger SPEC` checks a sample ledger.

`--profile-only --profile-spec SPEC` instead prints a descriptive profile of one
table (rows read, group counts, missing values) and checks nothing. Exit 0
complete or partial, 3 unavailable, 1 usage error.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import stat
import sys
import tempfile
from collections import Counter, defaultdict
SCHEMA = "lucid-lab.data_contract.v1"
# Contracts written under either older name run unchanged.
ACCEPTED_SCHEMAS = (SCHEMA, "mycelium.data_contract.v1", "mycelium-extra.data_contract.v1")
ALERT_SCHEMA = "lucid-lab.contract_alert.v1"
RESULT_SCHEMA = "lucid-lab.contract_result.v1"
MISSING = {"", "na", "n/a", "#n/a", "nan", "null", "none", "<na>"}
MAX_EVIDENCE = 5


class ContractError(Exception):
    pass


class TableGap(Exception):
    """The table, or a column of it, cannot be read here; the checks on it are gaps."""


class ReaderMissing(TableGap):
    """An optional reader (h5py) is not installed; kept apart from a table that is unreadable."""


class ReferenceMissing(Exception):
    """A reference file the contract declares does not exist; blocks, like a missing table."""


def is_missing(value):
    return value is None or value.strip().lower() in MISSING


def alert(kind, message, blocking, expected=None, observed=None, evidence=None, gap=False, cause=None):
    record = {
        "schema": ALERT_SCHEMA,
        "severity": "error" if blocking else ("gap" if gap else "warning"),
        "kind": kind,
        "message": message,
        "blocking": blocking,
    }
    if cause:
        record["cause"] = cause  # why the check could not run at all; absent when it ran
    if expected is not None:
        record["expected"] = expected
    if observed is not None:
        record["observed"] = observed
    if evidence:
        record["evidence"] = [str(item) for item in evidence[:MAX_EVIDENCE]]
        if len(evidence) > MAX_EVIDENCE:
            record["evidence"].append("... {} more".format(len(evidence) - MAX_EVIDENCE))
    return record

TAB_SEPARATED = (".tsv", ".tab", ".txt")


class TableShapeError(Exception):
    """The table parses but its shape makes every check on it untrustworthy; blocks."""


def read_table(path, wanted=None):
    """Return (columns, rows, unreadable): rows are dicts of strings, unreadable maps column to reason."""
    lower = path.lower()
    if lower.endswith(".h5ad"):
        return read_h5ad_obs(path, wanted)
    if lower.endswith(".csv"):
        delimiter = ","
    elif lower.endswith(TAB_SEPARATED):
        delimiter = "\t"
    else:
        raise TableGap("unsupported table format '{}'; export it to CSV or TSV".format(
            os.path.splitext(path)[1] or path))
    # Decode strictly: replacing bad bytes would merge distinct identifiers
    # (p\xff and p\xfe both become p\ufffd) and could fake a passing check.
    # Parse strictly too: lenient csv reads everything after an unclosed quote
    # into one field, so later rows silently vanish.
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle, delimiter=delimiter, strict=True)
            try:
                records, starts, last = [], [], 0
                for record in reader:
                    records.append(record)
                    starts.append(last + 1)  # physical line where this record begins
                    last = reader.line_num
            except csv.Error as error:
                raise TableShapeError("line {} cannot be parsed ({}), so later rows may be missing or "
                                      "merged".format(reader.line_num, error))
    except UnicodeDecodeError as error:
        raise TableGap("the table is not valid UTF-8 (byte {} at offset {}); re-export it as UTF-8".format(
            error.object[error.start:error.start + 1], error.start))
    if not records:
        return [], [], {}
    columns = records[0]
    # Blank header fields (trailing delimiters) cannot be named by a contract.
    repeated = sorted(c for c, n in Counter(columns).items() if n > 1 and c.strip())
    if repeated:
        raise TableShapeError("column '{}' appears more than once in the header, so a check on it "
                              "cannot tell which one the plan means".format("', '".join(repeated)))
    rows = []
    for line_no, record in zip(starts[1:], records[1:]):
        if not record:
            continue  # a blank line, as csv.DictReader skips it
        # Any extra field is malformed, even an empty one: the extra field may be
        # a leading row name, which shifts every value one column to the right.
        extra = record[len(columns):]
        if extra:
            hint = "; an R write.table export with row names does this, so re-export with " \
                "row.names = FALSE" if len(extra) == 1 else ""
            raise TableShapeError("line {} has more fields than the header ({} > {}), so its values "
                                  "cannot be assigned to columns{}".format(
                                      line_no, len(record), len(columns), hint))
        if not any(field.strip() for field in record):
            continue  # a ',,,' line (Excel padding) is no sample, so it must not count toward rows
        # A short row's absent trailing fields are missing values, never None.
        record = record[:len(columns)] + [""] * (len(columns) - len(record))
        rows.append(dict(zip(columns, record)))
    return columns, rows, {}


def decode(value):
    """UTF-8 bytes from an .h5ad, strictly; undecodable bytes make the column unreadable."""
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as error:
        raise TableGap("a value is not valid UTF-8 ({!r})".format(value[:error.end]))


def text(value):
    """One obs value as the string a CSV export would hold; missing values become ""."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return decode(value)
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, float) and value != value:
        return ""
    return str(value)


def attr(node, key, default=None):
    value = node.attrs.get(key, default)
    if isinstance(value, bytes):
        return decode(value)
    if hasattr(value, "tolist") and not isinstance(value, str):
        value = value.tolist()
    if isinstance(value, list):
        return [text(v) for v in value]
    return value


def obs_values(h5file, node, h5py):
    """A 1-D obs column as a list of strings, in AnnData's on-disk encodings.

    anndata >= 0.8 (dataframe 0.2.0): arrays and string arrays are datasets;
    categoricals are groups with `codes` and `categories`; nullable integer,
    boolean, and string arrays are groups with `values` and `mask`.
    anndata 0.7 (dataframe 0.1.0): a categorical is a dataset of codes whose
    `categories` attribute references `obs/__categories/<column>`.
    Anything else raises TableGap.
    """
    encoding = attr(node, "encoding-type", "")
    if isinstance(node, h5py.Group):
        if encoding == "categorical" and "codes" in node and "categories" in node:
            return decode_codes(node["codes"][()].tolist(), obs_values(h5file, node["categories"], h5py))
        if encoding in ("nullable-integer", "nullable-boolean", "nullable-string-array") \
                and "values" in node and "mask" in node:
            values = obs_values(h5file, node["values"], h5py)
            mask = node["mask"][()].tolist()
            if len(mask) != len(values):
                raise TableGap("its mask and values differ in length")
            return ["" if hidden else v for v, hidden in zip(values, mask)]
        raise TableGap("unrecognised encoding '{}'".format(encoding or "none"))
    if node.dtype.names or len(node.shape) != 1:
        raise TableGap("not a 1-D column (shape {}, encoding '{}')".format(node.shape, encoding or "none"))
    if "categories" in node.attrs and isinstance(node.attrs["categories"], h5py.Reference):
        categories = h5file[node.attrs["categories"]][()].tolist()
        return decode_codes(node[()].tolist(), [text(c) for c in categories])
    return [text(v) for v in node[()].tolist()]


def decode_codes(codes, categories):
    if (not isinstance(codes, list) or not isinstance(categories, list) or
            any(type(c) is not int or c < -1 or c >= len(categories) for c in codes)):
        raise TableGap("categorical codes must be integers naming a category, or -1 for missing")
    return ["" if c < 0 else categories[c] for c in codes]


def read_h5ad_obs(path, wanted=None):
    """Read obs from an .h5ad file through h5py; never reads X or layers."""
    try:
        import h5py
    except ImportError as error:
        raise ReaderMissing("h5py cannot be imported ({}), so the obs of an .h5ad file cannot be read; install "
                            "h5py or export obs to a TSV".format(error))
    try:
        h5file = h5py.File(path, "r")
    except (OSError, IOError) as error:
        raise TableGap("not readable as HDF5: {}".format(error))
    with h5file:
        obs = h5file.get("obs")
        if not isinstance(obs, h5py.Group) or attr(obs, "encoding-type") != "dataframe" \
                or not isinstance(attr(obs, "_index"), str) or attr(obs, "_index") not in obs:
            raise TableGap("obs is not in a recognised AnnData encoding (anndata 0.7 or later expected: "
                           "a dataframe group with an _index attribute)")
        index = attr(obs, "_index")
        order = attr(obs, "column-order", [])
        if not isinstance(order, list):
            order = [text(order)] if order else []
        columns = [index] + [c for c in order if c != index]
        missing = [c for c in columns if c not in obs]
        if missing:
            raise TableGap("obs lists columns it does not hold: " + ", ".join(missing))
        values, unreadable = {}, {}
        for column in columns:
            if wanted is not None and column not in wanted and column != index:
                continue  # read only what the contract names, plus the index for the row count
            try:
                values[column] = obs_values(h5file, obs[column], h5py)
            except TableGap as error:
                if column == index:
                    raise TableGap("its index '{}' is unreadable: {}".format(index, error))
                unreadable[column] = str(error)
        if len({len(v) for v in values.values()}) > 1:
            raise TableGap("obs columns differ in length")
    names = list(values)
    rows = [dict(zip(names, cells)) for cells in zip(*[values[c] for c in names])]
    return columns, rows, unreadable


def apply_filters(rows, filters, columns, kind):
    """Return (kept rows, warnings)."""
    warnings = []
    for rule in filters:
        column = rule.get("column")
        if "equals" in rule:
            allowed = {str(rule["equals"])}
            rows = [r for r in rows if r[column] in allowed]
        elif "in" in rule:
            allowed = {str(v) for v in rule["in"]}
            rows = [r for r in rows if r[column] in allowed]
        elif "not_in" in rule:
            banned = {str(v) for v in rule["not_in"]}
            rows = [r for r in rows if r[column] not in banned]
            # A row with no value passes a not_in filter by absence of evidence.
            unknown = sum(1 for r in rows if is_missing(r[column]))
            if unknown:
                warnings.append(alert(
                    kind, "{} rows have no value in filter column '{}' and were kept by its not_in "
                    "filter".format(unknown, column), False, observed="{} of {} rows".format(unknown, len(rows))))
        else:
            raise ContractError("filter needs equals, in, or not_in: {}".format(rule))
    return rows, warnings


def spelling_variants(rows, columns, kind):
    """Block when one value is spelled two ways that differ only in surrounding whitespace.

    "p1" and "p1 " compare as two units, which can hide a repeated cell or a
    shared unit, so the table's identities cannot be trusted as written.
    """
    alerts = []
    for column in columns:
        spellings = defaultdict(set)
        for r in rows:
            if not is_missing(r[column]):
                spellings[r[column].strip()].add(r[column])
        clashes = sorted(sorted(v) for v in spellings.values() if len(v) > 1)
        if clashes:
            alerts.append(alert(
                kind, "values of '{}' differ only in surrounding whitespace, so one identity may be "
                "counted twice".format(column), True, expected="one spelling per value",
                observed="{} values spelled more than one way".format(len(clashes)),
                evidence=[" / ".join(repr(s) for s in v) for v in clashes]))
    return alerts


def need(check, key):
    if key not in check:
        raise ContractError("{} check needs '{}'".format(check.get("kind"), key))
    return check[key]


def as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def having(rows, *keys):
    """The rows with a value in every one of `keys`.

    Each fact a check reports is derived from the rows complete in exactly the
    columns that fact needs, never from rows complete in all of the check's
    columns: a row missing one key still reveals the groups, units, and levels
    in its other keys, and those are held to the contract like any other.
    """
    return [r for r in rows if not any(is_missing(r[k]) for k in keys)]


def drop_missing(rows, keys, kind):
    """Rows complete in every key, plus a warning naming the rows that are not."""
    kept = having(rows, *keys)
    dropped = len(rows) - len(kept)
    warnings = []
    if dropped:
        warnings.append(alert(
            kind, "{} rows have a missing value in {} and were left out of this check".format(
                dropped, ", ".join(keys)),
            blocking=not kept, observed="{} of {} rows".format(dropped, len(rows))))
    return kept, warnings


def check_schema(check, columns, rows, ctx=None):
    missing = [c for c in need(check, "columns") if c not in columns]
    if not missing:
        return []
    return [alert("schema", "required columns are absent", True,
                  expected=", ".join(check["columns"]), observed="missing: " + ", ".join(missing))]


def check_cohort(check, columns, rows, ctx=None):
    alerts = []
    column = check.get("column")
    counted = rows
    if column is not None:
        # A row with no cohort value counts toward neither the levels nor the
        # row counts; no_missing below still sees every filtered row.
        counted, alerts = drop_missing(rows, [column], "cohort")
        present = Counter(r[column] for r in counted)
        levels = as_list(check.get("levels"))
        absent = [lvl for lvl in levels if str(lvl) not in present]
        if absent:
            alerts.append(alert(
                "cohort", "required levels of '{}' are absent after filtering".format(column), True,
                expected=", ".join(str(l) for l in levels),
                observed="absent: " + ", ".join(str(l) for l in absent),
                evidence=["{}={}".format(k, v) for k, v in sorted(present.items())]))
    if "min_rows" in check and len(counted) < int(check["min_rows"]):
        alerts.append(alert("cohort", "fewer rows than the plan assumes", True,
                            expected=">= {}".format(check["min_rows"]), observed=str(len(counted))))
    if "rows" in check and len(counted) != int(check["rows"]):
        alerts.append(alert("cohort", "row count differs from the plan", True,
                            expected=str(check["rows"]), observed=str(len(counted))))
    for col in as_list(check.get("no_missing")):
        n = sum(1 for r in rows if is_missing(r[col]))
        if n:
            alerts.append(alert("cohort", "'{}' has missing values".format(col), True,
                                expected="0 missing", observed="{} of {} rows".format(n, len(rows))))
    return alerts


def scoped(rows, unit, scope):
    """Rows whose unit value is qualified by its parents' values.

    With local labels (`derivation` 1 under line A and under line B are two
    derivations), a unit's identity is the full ancestor path. A row missing
    any scope value keeps no unit value, so it is left out like any row
    missing its unit.
    """
    if not scope:
        return rows
    out = []
    for r in rows:
        r = dict(r)
        parts = [r[c] for c in scope] + [r[unit]]
        # A JSON list, not a joined string: ("A/B", "C") and ("A", "B/C")
        # stay two identities.
        r[unit] = "" if any(is_missing(v) for v in parts) else json.dumps(parts)
        out.append(r)
    return out


def check_unit(check, columns, rows, ctx=None):
    unit = need(check, "unit")
    group = need(check, "group")
    within = as_list(check.get("within"))
    rows = scoped(rows, unit, as_list(check.get("unit_scope")))
    _, alerts = drop_missing(rows, [unit, group] + within, "unit_of_replication")
    # Repeats need every key; membership needs only unit and group; the groups
    # held to the minimum need only group (a group with no unit has 0 units).
    # On a sample ledger (`rows: samples`) several rows per unit are the
    # point (samples nested in a unit), so only membership and counts apply.
    cells = Counter((r[group],) + tuple(r[w] for w in within) + (r[unit],)
                    for r in having(rows, unit, group, *within))
    repeats = [] if check.get("rows") == "samples" else \
        sorted(key for key, n in cells.items() if n > 1)
    if repeats:
        labels = [group] + within + [unit]
        alerts.append(alert(
            "unit_of_replication",
            "a unit appears more than once in the same {} cell; rows are not independent units".format(
                " x ".join([group] + within)),
            True, expected="1 row per {} per cell".format(unit),
            observed="{} repeated cells".format(len(repeats)),
            evidence=[", ".join("{}={}".format(l, v) for l, v in zip(labels, key)) +
                      " ({} rows)".format(cells[key]) for key in repeats]))
    units = {r[group]: set() for r in having(rows, group)}
    for r in having(rows, unit, group):
        units[r[group]].add(r[unit])
    minimum = int(check.get("min_units_per_group", 2))
    small = sorted((g, len(u)) for g, u in units.items() if len(u) < minimum)
    if small:
        alerts.append(alert(
            "unit_of_replication", "groups with fewer distinct {} than required".format(unit), True,
            expected=">= {} per {}".format(minimum, group),
            observed=", ".join("{}={}".format(g, n) for g, n in small)))
    spans = Counter(u for members in units.values() for u in members)
    shared = sorted(u for u, n in spans.items() if n > 1)
    if shared and not check.get("units_may_span_groups", False):
        alerts.append(alert(
            "unit_of_replication", "some {} appear in more than one {} level".format(unit, group), True,
            expected="each {} in one {}".format(unit, group),
            observed="{} shared units".format(len(shared)), evidence=shared))
    return alerts


def distinct_levels(values):
    """Listed levels as the text a table compares them as, first spelling
    kept, duplicates dropped."""
    out = []
    for value in as_list(values):
        if str(value) not in out:
            out.append(str(value))
    return out


def check_pairing(check, columns, rows, ctx=None):
    unit = need(check, "unit")
    within = need(check, "within")
    rows = scoped(rows, unit, as_list(check.get("unit_scope")))
    _, alerts = drop_missing(rows, [unit, within], "pairing")
    # The units come from every row with a unit, the levels (when the contract
    # does not list them) from every row with a level: a unit seen at no level
    # is incomplete, and a level seen with no unit is still a level.
    observed_levels = sorted({r[within] for r in having(rows, within)})
    # Listed levels compare as text, like table values: "28" and 28 are one
    # level, and a level listed twice is still one side of the pairing.
    listed = distinct_levels(check.get("levels"))
    levels = listed or observed_levels
    # How many distinct sides the pairing must have. Only an explicit
    # `min_levels` sets a minimum (ledger contracts set it to 2). Without it,
    # any `levels` list keeps its 0.9.7 behavior, where every unit seen at
    # the listed levels passes: `levels: ["baseline"]` and a list that
    # collapses to one level (`["control", "control"]`) alike.
    minimum = check.get("min_levels") or 0
    if check.get("exact_levels") and check.get("levels"):
        extra = [lvl for lvl in observed_levels if lvl not in levels]
        absent = [lvl for lvl in levels if lvl not in observed_levels]
        if extra or absent:
            # The pairing licenses reuse across exactly these levels: any
            # other level would reuse units nothing verified, and a missing
            # one leaves the pairing unchecked.
            alerts.append(alert(
                "pairing", "levels of '{}' differ from the declared pairing levels".format(within),
                True, expected="exactly " + ", ".join(levels),
                observed="; ".join(filter(None, ["extra: " + ", ".join(extra) if extra else "",
                                                 "absent: " + ", ".join(absent) if absent else ""]))))
            return alerts
    seen = {r[unit]: set() for r in having(rows, unit)}
    if seen and len(levels) < minimum:
        # A pairing with one level pairs nothing: the other level's rows are
        # missing (an export left out), so the design cannot be checked.
        alerts.append(alert(
            "pairing", "fewer than {} distinct levels of '{}'; a pairing needs both sides".format(
                minimum, within),
            True, expected=">= {} distinct levels".format(minimum),
            observed=", ".join(levels) or "none"))
        return alerts
    if not seen or not levels:
        return alerts
    for r in having(rows, unit, within):
        seen[r[unit]].add(r[within])
    incomplete = sorted((u, sorted(set(levels) - s)) for u, s in seen.items() if set(levels) - s)
    if incomplete:
        alerts.append(alert(
            "pairing", "units are missing a level of '{}'".format(within), True,
            expected="every {} at {}".format(unit, ", ".join(levels)),
            observed="{} of {} units incomplete".format(len(incomplete), len(seen)),
            evidence=["{} lacks {}".format(u, ", ".join(m)) for u, m in incomplete]))
    return alerts


def _rank(matrix):
    """Rank of a small matrix, exactly, by elimination over fractions."""
    from fractions import Fraction

    rows = [[Fraction(v) for v in row] for row in matrix]
    rank, cols = 0, len(rows[0]) if rows else 0
    for col in range(cols):
        pivot = next((r for r in range(rank, len(rows)) if rows[r][col] != 0), None)
        if pivot is None:
            continue
        rows[rank], rows[pivot] = rows[pivot], rows[rank]
        for r in range(len(rows)):
            if r != rank and rows[r][col] != 0:
                factor = rows[r][col] / rows[rank][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[rank])]
        rank += 1
    return rank


def check_estimability(check, columns, rows, ctx=None):
    """Whether each contrast level stays estimable when every declared batch
    column is adjusted for at once.

    Per-column checks can all pass while the batches jointly determine the
    group: controls at (date 1, run 1) and treated at (date 2, run 1) or
    (date 1, run 2) make treatment the sum of the date-2 and run-2
    indicators. The design is the distinct (contrast, batches...) cells; a
    contrast level is estimable when its indicator adds rank beyond the
    intercept, the other levels, and all batch indicators.
    """
    batches = need(check, "batch")
    contrast = need(check, "contrast")
    scopes = check.get("batch_scopes") or {}
    for column in batches:
        rows = scoped(rows, column, as_list(scopes.get(column)))
    kept, alerts = drop_missing(rows, [contrast] + batches, "batch_estimability")
    present = sorted({r[contrast] for r in having(rows, contrast)})
    cells = sorted({(r[contrast],) + tuple(r[b] for b in batches) for r in kept})
    levels = sorted({c[0] for c in cells})
    lost = [lvl for lvl in present if lvl not in levels]
    if lost:
        # A model adjusting for every batch drops rows missing any of them;
        # a level with no complete row cannot be estimated at all.
        alerts.append(alert(
            "batch_estimability",
            "{} has no row with every batch column ({}), so a model adjusting for "
            "all of them cannot estimate it".format(", ".join(lost), ", ".join(batches)),
            True, expected="each level of {} with complete batch values".format(contrast),
            observed="lost: " + ", ".join(lost)))
        return alerts
    if len(levels) < 2:
        return alerts
    batch_levels = [sorted({c[i + 1] for c in cells}) for i in range(len(batches))]

    def design(drop_level=None):
        matrix = []
        for cell in cells:
            row = [1]
            row += [1 if cell[0] == lvl else 0 for lvl in levels[1:] if lvl != drop_level]
            for i, values in enumerate(batch_levels):
                row += [1 if cell[i + 1] == v else 0 for v in values[1:]]
            matrix.append(row)
        return matrix

    full = _rank(design())
    lost = [lvl for lvl in levels[1:] if _rank(design(drop_level=lvl)) == full]
    if lost:
        alerts.append(alert(
            "batch_estimability",
            "adjusting for {} together, the contrast of {} against {} cannot be "
            "estimated: the batches jointly determine it".format(
                ", ".join(batches), ", ".join(lost), levels[0]), True,
            expected="each level of {} estimable given all batch columns".format(contrast),
            observed="not estimable: " + ", ".join(lost),
            evidence=["{}={}: {}".format(contrast, c[0], ", ".join(
                "{}={}".format(b, v) for b, v in zip(batches, c[1:]))) for c in cells][:5]))
    return alerts


class _Echelon:
    """An exact row echelon form over the rationals, sparse and fraction-free.

    Rows are {column: integer}. Each added row is reduced against the pivots
    in the order they were made, so membership of a vector in the row space
    is one reduction: it is in the row space when nothing is left.
    """

    def __init__(self, prefer=None, budget=None):
        self.prefer = prefer or (lambda column: 0)
        self.pivots, self.order = {}, {}
        self.budget = budget  # an _AdvisoryBudget, or None for no limit

    class TooLarge(Exception):
        pass

    def reduce(self, row):
        import heapq
        from math import gcd

        row = {k: v for k, v in row.items() if v}
        heap = [(self.order[k], k) for k in row if k in self.pivots]
        heapq.heapify(heap)
        while heap:
            _, column = heapq.heappop(heap)
            a = row.get(column)
            if not a:
                continue
            pivot = self.pivots[column]
            if self.budget is not None:
                self.budget.spend(len(pivot) + len(row))
            b = pivot[column]
            out = {k: v * b for k, v in row.items()}
            for k, v in pivot.items():
                value = out.get(k, 0) - a * v
                if value:
                    if k not in out and k in self.pivots:
                        heapq.heappush(heap, (self.order[k], k))
                    out[k] = value
                else:
                    out.pop(k, None)
            common = 0
            for v in out.values():
                common = gcd(common, v)
                if common == 1:
                    break
            row = {k: v // common for k, v in out.items()} if common > 1 else out
        return row

    def add(self, row):
        row = self.reduce(row)
        if row:
            column = min(row, key=self.prefer)
            if row[column] < 0:
                row = {k: -v for k, v in row.items()}
            self.order[column] = len(self.order)
            self.pivots[column] = row

    def spans(self, row):
        return not self.reduce(row)

# Entry operations one paired_batch check may spend on elimination (about a
# second); past it the check reports that it did not run.
PAIRED_BATCH_BUDGET = 5000000
# Seconds all advisory checks in one run may take together, row preparation
# included; checks reached after it runs out are skipped with a warning.
ADVISORY_SECONDS = 1.0


class _AdvisoryBudget:
    """Work and wall-clock shared by the advisory checks of one run."""

    def __init__(self, ops=None, seconds=None):
        import time

        self.clock = time.monotonic
        self.ops = PAIRED_BATCH_BUDGET if ops is None else ops
        self.deadline = self.clock() + (ADVISORY_SECONDS if seconds is None else seconds)
        self.calls = 0

    def spend(self, n=1):
        self.ops -= n
        self.calls += 1
        if self.ops < 0 or (self.calls % 256 == 0 and self.clock() > self.deadline):
            raise _Echelon.TooLarge()

    def exhausted(self):
        return self.ops < 0 or self.clock() > self.deadline

UNKNOWN_GROUP = object()  # a row whose group is unknown: its own nuisance cells


def check_paired_batch(check, columns, rows, ctx=None):
    """See _paired_batch. Advisory: running out of budget anywhere (row
    preparation, elimination, contrast tests) discards partial results and
    reports that the check did not run; it never raises."""
    budget = check.get("_budget") or _AdvisoryBudget()
    try:
        return _paired_batch(check, rows, budget)
    except _Echelon.TooLarge:
        return [alert(
            "paired_batch", "the design is too large to check within the time advisory checks "
            "allow, so batch against the {} contrast was not checked".format(
                _clip(check.get("within"))),
            False, observed="{} rows, batch columns: {}".format(
                len(rows), ", ".join(_clip(b) for b in as_list(check.get("batch")))))]


def _paired_batch(check, rows, budget):
    """Whether the within-unit contrasts of a paired design survive batch.

    One design for the whole check: rows with a known unit and `within`
    value; a cell parameter for every observed (group, within) pair, every
    within level included whether `levels` declares it or not (a level
    outside the contrast can still identify a batch); the unit absorbed by
    differencing each unit's cells against its first; and one indicator per
    batch level. Cell parameters carry the group main effect and the
    group-by-within interaction, so a group that varies inside a unit (a
    donor's control and knockout lines) is modelled. A missing group is
    filled from the unit when the unit has one group, else the row keeps
    its own nuisance cells. Batch identities are scoped apart from the raw
    within value, so a column that is both keeps its levels.

    Contrasts: each `levels` level (default: every level) against the first
    one observed, within each group. A contrast blocks when it is estimable
    from the pairs before rows missing a batch are dropped but not after
    (missing values erased it), or estimable after the drop without batch
    but not with it (confounded). A contrast the pairs never estimate is
    left to the pairing check.
    """
    unit = need(check, "unit")
    within = need(check, "within")
    batches = as_list(need(check, "batch"))
    group = check.get("group")
    if group == within:
        group = None
    # Names and values as messages show them: clipped, so a pathological
    # column name or label cannot make the report enormous.
    unit_name, within_name = _clip(unit), _clip(within)
    batch_names = ", ".join(_clip(b) for b in batches)
    scopes = check.get("batch_scopes") or {}
    unit_ids = [r[unit] for r in scoped(rows, unit, as_list(check.get("unit_scope")))]
    batch_ids = [[r[b] for r in scoped(rows, b, as_list(scopes.get(b)))] for b in batches]
    # One record per row: (unit, group, within, batch identities), with the
    # raw within value whatever the batch scoping did to its column.
    budget.spend(len(rows) * (2 + len(batches)))
    records = [(unit_ids[i], r[group] if group else None, r[within],
                tuple(ids[i] for ids in batch_ids)) for i, r in enumerate(rows)]
    alerts = []
    if group:
        known = defaultdict(set)
        for u, g, _, _ in records:
            if not is_missing(u) and not is_missing(g):
                known[u].add(g)
        filled = []
        for u, g, w, b in records:
            if is_missing(g):
                g = next(iter(known[u])) if len(known.get(u, ())) == 1 else UNKNOWN_GROUP
            filled.append((u, g, w, b))
        unknown = sum(1 for u, g, w, _ in filled if g is UNKNOWN_GROUP and
                      not is_missing(u) and not is_missing(w))
        if unknown:
            alerts.append(alert(
                "paired_batch", "{} rows have no '{}' and their {} has no single one to fill it "
                "from; they are modelled as an unknown group".format(unknown, _clip(group), unit_name),
                False,
                observed="{} of {} rows".format(unknown, len(rows))))
        records = filled
    paired_rows = [r for r in records if not is_missing(r[0]) and not is_missing(r[2])]
    batched = [r for r in paired_rows if not any(is_missing(b) for b in r[3])]
    if len(batched) < len(paired_rows):
        alerts.append(alert(
            "paired_batch", "{} rows have a missing value in {}; a model adjusting for batch "
            "drops them (checked below for lost pairs)".format(len(paired_rows) - len(batched),
                                                    batch_names), False,
            observed="{} of {} rows".format(len(paired_rows) - len(batched), len(paired_rows))))
    contrasts = []
    listed = distinct_levels(check.get("levels"))
    observed = defaultdict(set)
    for _, g, w, _ in paired_rows:
        observed[g].add(w)
    for g in sorted((g for g in observed if g is not UNKNOWN_GROUP), key=str):
        levels = [lvl for lvl in (listed or sorted(observed[g])) if lvl in observed[g]]
        contrasts += [(g, lvl, levels[0]) for lvl in levels[1:]]
    if not contrasts:
        return alerts

    def key(g):
        # Tagged, so a recorded label (even "?") never meets the unknown group.
        return ("unknown",) if g is UNKNOWN_GROUP else ("label", g)

    def echelon(records, with_batch):
        # Batch columns pivot first; ties go to the first key in the row.
        ech = _Echelon(prefer=lambda column: 0 if column[0] == "b" else 1, budget=budget)
        first, seen = {}, set()
        # Repeated samples of one cell (aliquots, images) add nothing; the
        # rest keep the table's order.
        for u, g, w, b in dict.fromkeys((u, key(g), w, b if with_batch else ())
                                        for u, g, w, b in records):
            vector = {("c", g, w): 1}
            vector.update((("b", i, v), 1) for i, v in enumerate(b))
            if u not in first:
                first[u] = vector
                continue
            difference = dict(vector)
            for k, v in first[u].items():
                difference[k] = difference.get(k, 0) - v
            signature = frozenset((k, v) for k, v in difference.items() if v)
            if signature and signature not in seen:
                seen.add(signature)
                ech.add(difference)
        return ech

    def vector(contrast):
        g, lvl, ref = contrast
        return {("c", key(g), lvl): 1, ("c", key(g), ref): -1}

    before, after = echelon(paired_rows, False), echelon(batched, False)
    adjusted = echelon(batched, True)
    erased, confounded = [], []
    for contrast in contrasts:
        if not before.spans(vector(contrast)):
            continue  # no pair estimates it: the pairing check's to report
        if not after.spans(vector(contrast)):
            erased.append(contrast)
        elif not adjusted.spans(vector(contrast)):
            confounded.append(contrast)

    def label(contrasts):
        shown = "; ".join("{} vs {}".format(_side_label(group, (g, lvl)), _clip(ref))
                          for g, lvl, ref in contrasts[:5])
        return shown + ("; and {} more".format(len(contrasts) - 5) if len(contrasts) > 5 else "")

    if erased:
        alerts.append(alert(
            "paired_batch",
            "missing {} values leave no {} with both sides of the {} contrast, so a model "
            "adjusting for batch has no pair to estimate it from".format(
                batch_names, unit_name, within_name), False,
            expected="pairs with batch values on both sides",
            observed="no complete pair: " + label(erased)))
    if confounded:
        involved = {(g, lvl) for g, lvl, _ in confounded} | {(g, ref) for g, _, ref in confounded}
        by_unit = defaultdict(set)
        for u, g, w, b in batched:
            if (g, w) in involved:
                by_unit[u].add("{}@{}".format(_clip(w), _clip("/".join(b))))
        alerts.append(alert(
            "paired_batch",
            "within {}, the {} contrast cannot be separated from {}: the pairs are split "
            "across batches in step with it".format(unit_name, within_name, batch_names), False,
            expected="each {} contrast estimable within {} after adjusting for {}".format(
                within_name, unit_name, batch_names),
            observed="not estimable: " + label(confounded),
            evidence=["{}={}: {}".format(unit_name, _clip(u), _clip(", ".join(sorted(v))))
                      for u, v in sorted(by_unit.items())[:5]]))
    share = check.get("max_share")
    if share is None:
        return alerts
    # Estimable is not the same as well supported: eight donors with base in
    # run 1 and week 4 in run 2, and two with both visits in run 3, leave the
    # visit effect resting on two donors. Among the units split across
    # batches, the most common batch on one side is the step; it warns when
    # that one batch carries one side for more than `max_share` of the
    # paired units. Counterbalanced splits (half each way, or a rotation
    # through three runs) and randomized runs spread both sides out.
    budget.spend(len(batched))
    batch_sets = defaultdict(lambda: defaultdict(set))  # (group, within) -> unit -> batches
    for u, g, w, b in batched:
        batch_sets[(g, w)][u].add(b)
    reported = set(confounded) | set(erased)
    hits = []
    for contrast in contrasts:
        g, lvl, ref = contrast
        budget.spend()
        if contrast in reported:
            continue
        on_ref, on_lvl = batch_sets.get((g, ref), {}), batch_sets.get((g, lvl), {})
        budget.spend(len(on_ref))
        pairs = [(on_ref[u], on_lvl[u]) for u in on_ref if u in on_lvl]
        steps = Counter()
        for a, b in pairs:
            if not a & b:
                steps.update((ref, t) for t in a)
                steps.update((lvl, t) for t in b)
        if not steps:
            continue
        (level, batch), count = max(steps.items(), key=lambda item: item[1])
        if count / len(pairs) > share:
            hits.append((contrast, count, len(pairs), level, batch))
    if hits:
        # One warning per check: a count and at most five examples.
        examples = ["{} vs {}: {} of {} units have {} in {} and the other side in another "
                    "batch".format(_side_label(group, (g, lvl)), _clip(ref), count, n, _clip(level),
                                   _clip("/".join(batch)))
                    for (g, lvl, ref), count, n, level, batch in hits[:5]]
        alerts.append(alert(
            "paired_batch",
            "within {}, {} {} contrast{} rest{} mostly on pairs split across {} in step with "
            "{}".format(unit_name, len(hits), within_name, "s" if len(hits) > 1 else "",
                        "" if len(hits) > 1 else "s", batch_names,
                        "them" if len(hits) > 1 else "it"), False,
            expected="at most {} of {} with one side in the same batch and the other "
                     "elsewhere".format(percent(share), unit_name),
            observed="; ".join(examples) +
                     ("; and {} more".format(len(hits) - 5) if len(hits) > 5 else "")))
    return alerts


def _side_label(group, side):
    if group:
        return "{}={}: {}".format(_clip(group), _clip(side[0]), _clip(side[1]))
    return _clip(side[1])


def _clip(value, limit=120):
    """A name or value as a message shows it: at most `limit` characters."""
    text = str(value)
    return text if len(text) <= limit else text[:limit - 3] + "..."


def check_unique(check, columns, rows, ctx=None):
    cols = need(check, "columns")
    alerts = []
    missing = [r for r in rows if any(is_missing(r[c]) for c in cols)]
    if missing:
        alerts.append(alert(
            "unique", "rows have no value in {}".format(", ".join(cols)), True,
            expected="a value in every row", observed="{} of {} rows".format(len(missing), len(rows))))
    counts = Counter(tuple(r[c] for c in cols) for r in having(rows, *cols))
    repeated = sorted(key for key, n in counts.items() if n > 1)
    if repeated:
        alerts.append(alert(
            "unique", "values of {} repeat; each row must be one distinct sample".format(
                ", ".join(cols)), True,
            expected="each value once", observed="{} repeated values".format(len(repeated)),
            evidence=[", ".join(key) + " ({} rows)".format(counts[key]) for key in repeated]))
    return alerts


def check_nesting(check, columns, rows, ctx=None):
    """Every finer level sits under exactly one value of the level above.

    With global labels a dish called "3" under two preparations is two dishes
    sharing a name, which every later unit count would merge; it blocks. With
    `local_labels`, labels are qualified by their parents, so the nesting
    holds by construction and only missing values are reported.
    """
    levels = need(check, "levels")
    local = bool(check.get("local_labels", False))
    alerts = []
    for coarse, fine in zip(levels, levels[1:]):
        kept, warnings = drop_missing(rows, [coarse, fine], "nesting")
        alerts.extend(warnings)
        if local:
            continue
        parents = defaultdict(set)
        for r in kept:
            parents[r[fine]].add(r[coarse])
        crossed = sorted((f, sorted(p)) for f, p in parents.items() if len(p) > 1)
        if crossed:
            alerts.append(alert(
                "nesting", "'{}' values sit under more than one '{}'".format(fine, coarse), True,
                expected="each {} under one {} (or declare local_labels)".format(fine, coarse),
                observed="{} {} values crossed".format(len(crossed), fine),
                evidence=["{}={} under {}={}".format(fine, f, coarse, ", ".join(p))
                          for f, p in crossed]))
    return alerts


def check_batch(check, columns, rows, ctx=None):
    batch = need(check, "batch")
    contrast = need(check, "contrast")
    rows = scoped(rows, batch, as_list(check.get("batch_scope")))
    batched, alerts = drop_missing(rows, [batch, contrast], "batch_confounding")
    observed = sorted({r[contrast] for r in having(rows, contrast)})
    if len(observed) < 2:
        return alerts + [alert("batch_confounding", "the contrast has fewer than two levels", True,
                               observed=", ".join(observed) or "none")]
    # A level seen only with a missing batch drops out of the batch table, so
    # its confounding with batch cannot be checked at all.
    levels = sorted({r[contrast] for r in batched})
    unbatched = sorted(set(observed) - set(levels))
    if unbatched:
        alerts.append(alert(
            "batch_confounding", "contrast levels with no known batch; their batch confounding cannot "
            "be checked", True, expected="every {} level has rows with a {}".format(contrast, batch),
            observed=", ".join(unbatched)))
    if not batched:
        return alerts
    table = defaultdict(Counter)
    for r in batched:
        table[r[batch]][r[contrast]] += 1
    evidence = ["{}: {}".format(b, ", ".join("{}={}".format(l, c[l]) for l in levels if c[l]))
                for b, c in sorted(table.items())]
    single = sorted(b for b, c in table.items() if len(c) == 1)
    if len(single) == len(table):
        alerts.append(alert(
            "batch_confounding", "'{}' is fully nested in '{}': no batch holds two contrast levels".format(
                contrast, batch), True,
            expected="batches shared across {} levels".format(contrast),
            observed="{} of {} batches single-level".format(len(single), len(table)), evidence=evidence))
        return alerts
    if single:
        alerts.append(alert(
            "batch_confounding", "some batches hold only one '{}' level".format(contrast), False,
            observed="{} of {} batches single-level".format(len(single), len(table)),
            evidence=["{}: {}".format(b, next(iter(table[b]))) for b in single]))
    components = level_components(table, levels)
    if len(components) > 1:
        alerts.append(alert(
            "batch_confounding",
            "contrast levels fall into groups that share no batch; any comparison across groups is "
            "confounded with batch",
            True, expected="every level linked to every other through shared batches",
            observed=" | ".join(", ".join(group) for group in components),
            evidence=["{}: {}".format(", ".join(group), ", ".join(
                sorted(b for b, c in table.items() if any(c[l] for l in group)))) for group in components]))
    isolated = {l for group in components if len(group) == 1 for l in group}
    lone = sorted(l for l in levels if l not in isolated
                  and sum(1 for c in table.values() if c[l]) == 1)
    if lone:
        alerts.append(alert(
            "batch_confounding", "contrast levels measured in a single batch", False,
            observed=", ".join(lone)))
    share = check.get("max_share")
    if share is not None:
        totals = Counter(r[contrast] for r in batched)
        over = [(b, l) for b, c in sorted(table.items()) for l in levels
                if c[l] and c[l] / float(totals[l]) > share]
        if over:
            alerts.append(alert(
                "batch_confounding",
                "a batch holds more than {} of a '{}' level".format(percent(share), contrast), False,
                expected="each batch at most {} of each {} level".format(percent(share), contrast),
                observed="{} batch-level pairs over".format(len(over)),
                evidence=["{} holds {} of {} {} rows ({})".format(
                    b, table[b][l], totals[l], l, percent(table[b][l] / float(totals[l]))) for b, l in over]))
    return alerts


def level_components(table, levels):
    """Contrast levels grouped by the batches that connect them, each group sorted."""
    parent = {l: l for l in levels}

    def root(level):
        while parent[level] != level:
            parent[level] = parent[parent[level]]
            level = parent[level]
        return level

    for counts in table.values():
        present = [l for l in levels if counts[l]]
        for other in present[1:]:
            parent[root(other)] = root(present[0])
    groups = defaultdict(list)
    for level in levels:
        groups[root(level)].append(level)
    return sorted(sorted(group) for group in groups.values())


def percent(share):
    return "{:.0f}%".format(100 * share)


def cross_table(check, rows):
    """The batch-by-contrast row counts the check ran on, shown on every run."""
    batch, contrast = check["batch"], check["contrast"]
    rows = [r for r in rows if not is_missing(r[batch]) and not is_missing(r[contrast])]
    counts = defaultdict(Counter)
    for r in rows:
        counts[r[batch]][r[contrast]] += 1
    return {"batch": batch, "contrast": contrast, "levels": sorted({r[contrast] for r in rows}),
            "counts": dict((b, dict(c)) for b, c in sorted(counts.items()))}


def render_cross_table(table):
    """Counts with each cell's share of its contrast level, as plain aligned text."""
    levels = table["levels"]
    totals = Counter()
    for counts in table["counts"].values():
        totals.update(counts)
    header = ["{} \\ {}".format(table["batch"], table["contrast"])] + levels + ["total"]
    body = []
    for b, counts in sorted(table["counts"].items()):
        cells = ["{} ({})".format(counts.get(l, 0), percent(counts.get(l, 0) / float(totals[l])))
                 for l in levels]
        body.append([b] + cells + [str(sum(counts.values()))])
    body.append(["total"] + [str(totals[l]) for l in levels] + [str(sum(totals.values()))])
    widths = [max(len(row[i]) for row in [header] + body) for i in range(len(header))]
    return ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in [header] + body]

# ------------------------------------------------- unique_key and the declared checks


def resolve(base_dir, path):
    return path if os.path.isabs(path) else os.path.join(base_dir, path)


def failed(kind, message, observed=None, evidence=None, expected=None):
    return alert(kind, message, True, expected=expected, observed=observed, evidence=evidence)


def read_lines(path):
    """One identifier per line, strict UTF-8; blank lines and lines starting with # are skipped."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return [line.strip() for line in handle if line.strip() and not line.lstrip().startswith("#")]
    except UnicodeDecodeError as error:
        raise TableGap("the list is not valid UTF-8 (offset {}); re-export it as UTF-8".format(error.start))


def load_keys(spec, base_dir, extra=()):
    """Keys, and rows when a column names them, from an independent file the contract declares.

    spec: {"path"} and one of "column" (optional "filters"), "header" (optional "exclude"), "lines".
    Returns (keys in file order, rows). Raises ReferenceMissing, TableGap or TableShapeError.
    """
    path = resolve(base_dir, spec["path"])
    if not os.path.isfile(path):
        raise ReferenceMissing("not found: " + spec["path"])
    if spec.get("lines"):
        return read_lines(path), []
    named = [spec["column"]] + list(extra) + [f["column"] for f in spec.get("filters", [])] \
        if "column" in spec else []
    columns, rows, unreadable = read_table(path, set(named) if named else None)
    if spec.get("header"):
        return [c for c in columns if c not in as_list(spec.get("exclude"))], []
    absent = sorted(set(c for c in named if c not in columns))
    if absent:
        raise TableShapeError("the file lacks column(s) " + ", ".join(absent))
    bad = sorted(set(c for c in named if c in unreadable))
    if bad:
        raise TableGap("column(s) cannot be read: " + ", ".join(bad))
    rows, _ = apply_filters(rows, spec.get("filters", []), columns, "reference")
    return [r[spec["column"]] for r in rows], rows


def gap_cause(error, default="table_unreadable"):
    return "optional_reader_missing" if isinstance(error, ReaderMissing) else default


def reference_failure(kind, error, what):
    """A declared file that cannot be used is never a pass: unreadable is a gap, missing or malformed blocks."""
    if isinstance(error, TableGap):
        return alert(kind, "the {} cannot be read, so this check did not run".format(what), False,
                     observed=str(error), gap=True, cause=gap_cause(error, "reference_unreadable"))
    return alert(kind, "the {} the contract declares cannot be used".format(what), True, observed=str(error),
                 cause="reference_unusable")


def repeated(values):
    return sorted(v for v, n in Counter(values).items() if n > 1)


def quoted(values):
    return ["'{}'".format(v) if v else "'' (empty)" for v in values]


def check_sample_alignment(check, columns, rows, ctx=None):
    kind, spec = "sample_alignment", check["reference"]
    extra = as_list(check.get("agree_on"))
    try:
        ref_keys, ref_rows = load_keys(spec, ctx["base_dir"], extra)
    except (ReferenceMissing, TableGap, TableShapeError) as error:
        return [reference_failure(kind, error, "independent key list")]
    if check.get("header_keys"):
        keys = [c for c in columns if c not in as_list(check.get("exclude"))]
    else:
        keys = [r[check["key"]] for r in rows]
    alerts = []
    for side, values in (("the table", keys), ("the independent list", ref_keys)):
        empty = sum(1 for v in values if is_missing(v))
        if empty:
            alerts.append(failed(kind, "{} has empty or missing keys".format(side),
                                 "{} of {}".format(empty, len(values))))
        again = repeated([v for v in values if not is_missing(v)])
        if again:
            alerts.append(failed(kind, "{} repeats keys".format(side), "{} repeated keys".format(len(again)),
                                 evidence=quoted(again)))
    have, want = set(keys), set(ref_keys)
    if len(have) != len(want):
        alerts.append(failed(kind, "the table and the independent list hold different numbers of keys",
                             "table {}, list {}".format(len(have), len(want)), expected="the same distinct keys"))
    for message, only in (("keys in the table but not in the independent list", sorted(have - want)),
                          ("keys in the independent list but not in the table", sorted(want - have))):
        if only:
            alerts.append(failed(kind, message, "{} keys".format(len(only)), evidence=quoted(only)))
    if extra:
        theirs = {}
        for r in ref_rows:
            theirs.setdefault(r[spec["column"]], r)
        wrong = ["{}: {} is {} in the table but {} in the list".format(r[check["key"]], col, r[col],
                                                                       theirs[r[check["key"]]][col])
                 for r in rows if r[check["key"]] in theirs for col in extra
                 if r[col] != theirs[r[check["key"]]][col]]
        if wrong:
            alerts.append(failed(kind, "values differ between the table and the independent list",
                                 "{} differing values".format(len(wrong)), evidence=wrong))
    return alerts

MONTH = "(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE_LIKE = re.compile(
    r"^(?:\d{{1,2}}-{m}(?:-\d{{2,4}})?|{m}-\d{{1,2}}(?:-\d{{2,4}})?|\d{{4}}-\d{{1,2}}-\d{{1,2}}"
    r"|\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{2,4}})$".format(m=MONTH), re.IGNORECASE)


def check_identifiers(check, columns, rows, ctx=None):
    kind, column = "identifiers", check["column"]
    ids = [r[column] for r in rows]
    alerts = []
    empty = sum(1 for v in ids if is_missing(v))
    if empty:
        alerts.append(failed(kind, "'{}' has empty or missing identifiers".format(column),
                             "{} of {} rows".format(empty, len(ids))))
    again = repeated([v for v in ids if not is_missing(v)])
    if again:
        alerts.append(failed(kind, "'{}' repeats identifiers".format(column),
                             "{} repeated identifiers".format(len(again)), evidence=quoted(again)))
    if "namespace" in check:
        try:
            names, _ = load_keys(check["namespace"], ctx["base_dir"])
        except (ReferenceMissing, TableGap, TableShapeError) as error:
            return alerts + [reference_failure(kind, error, "identifier namespace")]
        known = set(n for n in names if not is_missing(n))
        if not known:
            return alerts + [alert(kind, "the declared namespace holds no identifiers, so it cannot be an "
                                         "authority", False, gap=True, cause="reference_unusable")]
        outside = sorted(set(v for v in ids if not is_missing(v) and v not in known))
        if outside:
            alerts.append(failed(
                kind, "identifiers that are not in the declared namespace", "{} identifiers".format(len(outside)),
                evidence=quoted(outside),
                expected="every identifier in the namespace (exact match; nothing is repaired or renamed)"))
        return alerts
    # No authority: whatever the strings look like, they cannot be certified.
    datelike = sorted(set(v for v in ids if DATE_LIKE.match(v.strip())))
    if datelike:
        alerts.append(alert(
            kind, "date-like identifiers: a spreadsheet may have rewritten symbols as dates, but legitimate or "
                  "corrupted cannot be told without a declared namespace", False,
            observed="{} date-like identifiers".format(len(datelike)), evidence=quoted(datelike)))
    alerts.append(alert(kind, "no identifier namespace is declared, so identifier validity is unverified; only "
                              "empties and repeats were checked", False, gap=True))
    return alerts


def check_unique_key(check, columns, rows, ctx=None):
    kind, names = "unique_key", as_list(check["columns"])
    alerts = []
    for col in names:
        empty = [i + 1 for i, r in enumerate(rows) if is_missing(r[col])]
        if empty:
            alerts.append(failed(kind, "'{}' has empty or missing values, so it cannot be a key".format(col),
                                 "{} of {} rows".format(len(empty), len(rows)),
                                 evidence=["row {} after filters".format(i) for i in empty]))
    if alerts:
        return alerts
    counts = Counter(tuple(r[c] for c in names) for r in rows)
    again = sorted((k, n) for k, n in counts.items() if n > 1)
    if again:
        alerts.append(failed(kind, "the key ({}) is not unique".format(", ".join(names)),
                             "{} repeated keys".format(len(again)), expected="1 row per key",
                             evidence=["{} ({} rows)".format(", ".join(k), n) for k, n in again]))
    return alerts


def sample_facts(array, properties):
    """Facts about a bounded sample of numeric values (numpy is present whenever h5py is)."""
    import numpy as np
    facts = {"violations": {}, "nonfinite": 0, "sampled": int(array.size)}
    if array.dtype.kind not in "iufb":
        facts["not_numeric"] = str(array.dtype)
        return facts
    values = array.astype("float64").ravel()
    finite = np.isfinite(values)
    facts["nonfinite"] = int(values.size - finite.sum())
    values = values[finite]
    if values.size == 0:
        return facts
    facts["min"], facts["max"] = float(values.min()), float(values.max())
    tests = {"non_negative": values < 0, "integer_valued": values != np.floor(values)}
    if "max_at_most" in properties:
        tests["max_at_most"] = values > properties["max_at_most"]
    for name, bad in tests.items():
        if properties.get(name, False) is not False and bad.any():  # max_at_most 0 is a limit
            facts["violations"][name] = int(bad.sum())
    return facts


def inspect_h5ad_path(path, h5_path, properties, cap):
    """Does `h5_path` (X, layers/<name>, obsm/<name>) exist, and what do up to `cap` of its values look like?

    Never loads the matrix whole: a dense array is read by leading rows, a CSR/CSC matrix by its first
    stored values (implicit zeros are not counted). Raises ReaderMissing or TableGap.
    """
    try:
        import h5py
        import numpy as np
    except ImportError as error:
        raise ReaderMissing("h5py cannot be imported ({}), so the layer cannot be inspected; install h5py in "
                            "the environment the check runs in".format(error))
    try:
        h5file = h5py.File(path, "r")
    except (OSError, IOError) as error:
        raise TableGap("not readable as HDF5: {}".format(error))
    with h5file:
        node = h5file.get(h5_path)
        if node is None:
            return {"exists": False}
        facts = {"exists": True}
        if not properties:
            return facts
        if isinstance(node, h5py.Dataset):
            shape = node.shape
            facts["total"] = int(np.prod(shape)) if shape else 1
            if node.dtype.kind not in "iufb":
                facts["not_numeric"] = str(node.dtype)
                return facts
            width = max(1, int(np.prod(shape[1:]))) if shape else 1
            sample = np.asarray(node[:max(1, cap // width)] if shape else node[()]).ravel()[:cap]
        elif isinstance(node, h5py.Group) and attr(node, "encoding-type") in ("csr_matrix", "csc_matrix") \
                and isinstance(node.get("data"), h5py.Dataset):
            facts["total"] = int(node["data"].shape[0])
            sample = np.asarray(node["data"][:cap])
        else:
            facts["unsupported"] = "not a dense array or a CSR/CSC matrix (encoding '{}')".format(
                attr(node, "encoding-type", "") or "none")
            return facts
        facts.update(sample_facts(sample, properties))
        return facts


def check_h5ad_layer(check, columns, rows, ctx=None):
    kind, h5_path, properties = "h5ad_layer", check["h5_path"], check.get("properties", {})
    try:
        facts = inspect_h5ad_path(ctx["path"], h5_path, properties, check.get("sample_values", 100000))
    except TableGap as error:
        return [alert(kind, "the layer cannot be inspected, so this check did not run", False,
                      observed=str(error), gap=True, cause=gap_cause(error))]
    if not facts["exists"]:
        return [failed(kind, "the required path is absent from the file", "no '{}'".format(h5_path),
                       expected="'{}' present".format(h5_path))]
    if not properties:
        return []
    if "unsupported" in facts or "not_numeric" in facts:
        return [alert(kind, "the declared properties cannot be judged for '{}'".format(h5_path), False, gap=True,
                      cause="values_not_judgeable",
                      observed=facts.get("unsupported") or "values are not numeric ({})".format(facts["not_numeric"]))]
    alerts = []
    for name, count in sorted(facts["violations"].items()):
        alerts.append(failed(
            kind, "'{}' violates a declared property: {}".format(h5_path, name),
            "{} of {} sampled values; observed min {}, max {}".format(count, facts["sampled"], facts["min"],
                                                                      facts["max"]),
            expected=name if properties[name] is True else "{} {}".format(name, properties[name])))
    if facts["sampled"] == 0:
        alerts.append(alert(kind, "'{}' has no values to inspect".format(h5_path), False, gap=True,
                            cause="values_not_judgeable"))
    elif facts["nonfinite"]:
        alerts.append(alert(kind, "'{}' holds NaN or infinite values, which these properties cannot judge".format(
            h5_path), False, gap=True, cause="values_not_judgeable",
            observed="{} of {} sampled values".format(facts["nonfinite"], facts["sampled"])))
    elif not alerts and facts["sampled"] < facts["total"]:
        alerts.append(alert(kind, "the declared properties held in the first {} of {} stored values only; the "
                                  "rest was not read".format(facts["sampled"], facts["total"]), False))
    return alerts

# A limit each declared check always prints, because passing it proves less than it sounds like.
KIND_NOTES = {
    "sample_alignment": "keys are compared as sets: order is not compared (it is no failure for keyed data), and "
                        "equal key sets do not show the analysis uses them correctly (a positional use of the "
                        "inputs needs a project shuffle-invariance test)",
    "identifiers": "strings are compared exactly with an independent namespace; without one the check is a gap, "
                   "and no identifier is repaired or renamed",
    "h5ad_layer": "checks the path and the declared properties of a bounded sample; this cannot tell which "
                  "normalization algorithm produced the values",
}

# ---------------------------------------------------------------- contract validation


def fail(where, message):
    raise ContractError("{} {}".format(where, message).strip())


def is_scalar(value):
    return isinstance(value, str) or (isinstance(value, (int, float)) and not isinstance(value, bool))


def validate_column(where, check, key, required=False):
    if key not in check:
        if required:
            fail(where, "needs '{}'".format(key))
        return
    if not isinstance(check[key], str) or not check[key]:
        fail(where, "'{}' must be a column name (a non-empty string): {}".format(
            key, json.dumps(check[key])))


def validate_columns(where, check, key, allow_single=False, required=False):
    """A list of column names; `allow_single` also accepts one name, as as_list() does."""
    if key not in check:
        if required:
            fail(where, "needs '{}'".format(key))
        return
    value = check[key]
    if allow_single and isinstance(value, str) and value:
        return
    if not isinstance(value, list) or (required and not value) \
            or not all(isinstance(c, str) and c for c in value):
        fail(where, "'{}' must be a list of column names: {}".format(key, json.dumps(value)))


def validate_count(where, check, key, minimum):
    if key in check:
        value = check[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            fail(where, "'{}' must be a whole number of at least {}: {}".format(
                key, minimum, json.dumps(value)))


def validate_levels(where, check):
    if "levels" in check:
        levels = check["levels"]
        if check.get("kind") in ("cohort", "pairing") and is_scalar(levels):
            return
        if not isinstance(levels, list) or not levels or not all(is_scalar(l) for l in levels):
            fail(where, "'levels' must be a non-empty list of strings or numbers: {}".format(
                json.dumps(levels)))


def validate_filters(where, filters):
    if not isinstance(filters, list):
        fail(where, "filters must be a list: {}".format(json.dumps(filters)))
    for n, rule in enumerate(filters):
        at = "{}filters[{}]".format(where + " " if where else "", n)
        if not isinstance(rule, dict):
            fail(at, "must be an object")
        reject_unknown(at, rule, FILTER_KEYS)
        if "column" not in rule:
            fail(at, "needs a 'column'")
        validate_column(at, rule, "column")
        ops = [op for op in ("equals", "in", "not_in") if op in rule]
        if len(ops) != 1:
            fail(at, "needs exactly one of equals, in, not_in")
        op = ops[0]
        values = [rule[op]] if op == "equals" else rule[op]
        if op != "equals" and not isinstance(values, list):
            fail(at, "'{}' must be a list".format(op))
        if not all(is_scalar(v) for v in values):
            fail(at, "values must each be a string or number (compared as text): {}".format(
                json.dumps(rule[op])))

NOTES = ("note", "reason")  # free text, recorded with the contract and never read
CONTRACT_KEYS = {"schema", "table", "filters", "checks"} | set(NOTES)
CHECK_KEYS = {"kind", "id", "table", "filters", "label"} | set(NOTES)
KIND_KEYS = {
    "schema": {"columns"},
    "cohort": {"column", "levels", "min_rows", "rows", "no_missing"},
    "unit_of_replication": {"unit", "group", "within", "min_units_per_group", "units_may_span_groups",
                            "rows", "unit_scope"},
    "pairing": {"unit", "within", "levels", "unit_scope", "exact_levels", "min_levels"},
    "batch_confounding": {"batch", "contrast", "max_share", "batch_scope"},
    "batch_estimability": {"batch", "contrast", "batch_scopes"},
    "paired_batch": {"unit", "within", "batch", "group", "unit_scope", "batch_scopes", "max_share",
                     "levels"},
    "unique": {"columns"},
    "nesting": {"levels", "local_labels"},
    "unique_key": {"columns"},
    "sample_alignment": {"key", "header_keys", "exclude", "reference", "agree_on"},
    "identifiers": {"column", "namespace"},
    "h5ad_layer": {"h5_path", "properties", "sample_values"},
}
# Kinds that compare against declared evidence: nothing else in the check is read, so a contract cannot
# carry a severity or a waiver that softens one of them.
DECLARED = ("unique_key", "sample_alignment", "identifiers", "h5ad_layer")
NO_ROWS = ("h5ad_layer",)  # reads its own file, not the table's rows
FILTER_KEYS = {"column", "equals", "in", "not_in"}


def reject_unknown(where, value, known):
    """An unread key is an assumption the contract states but nothing checks."""
    unknown = sorted(set(value) - known)
    if unknown:
        fail(where, "does not accept: {} (unknown key '{}'; a misspelled key would silently drop an "
                    "assumption); known keys: {}".format(", ".join(unknown), unknown[0], ", ".join(sorted(known))))


def reject_duplicate_keys(pairs):
    """json object_pairs_hook: a repeated key would silently keep only its last value."""
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ContractError("duplicate key '{}' in the contract".format(key))
        seen[key] = value
    return seen

PROPERTIES = {"non_negative": bool, "integer_valued": bool, "max_at_most": (int, float)}


def names_list(value, what, index):
    if not isinstance(value, list) or not value or any(not isinstance(v, str) or not v for v in value):
        raise ContractError("checks[{}] {} must be a nonempty list of names".format(index, what))


def validate_source(spec, what, index):
    """An independent file the contract declares: a table column, a table header, or a list of lines."""
    allowed = {"path", "column", "header", "lines", "exclude", "filters"}
    if not isinstance(spec, dict) or set(spec) - allowed:
        raise ContractError("checks[{}] {} must be an object with only {}".format(
            index, what, ", ".join(sorted(allowed))))
    if not isinstance(spec.get("path"), str) or not spec["path"]:
        raise ContractError("checks[{}] {} needs a file path".format(index, what))
    forms = [k for k in ("column", "header", "lines") if k in spec]
    if len(forms) != 1:
        raise ContractError("checks[{}] {} needs exactly one of column, header, or lines".format(index, what))
    if forms[0] == "column" and (not isinstance(spec["column"], str) or not spec["column"]):
        raise ContractError("checks[{}] {} column must be a nonempty name".format(index, what))
    if forms[0] != "column" and spec[forms[0]] is not True:
        raise ContractError("checks[{}] {} {} must be true".format(index, what, forms[0]))
    if "exclude" in spec:
        if forms[0] != "header":
            raise ContractError("checks[{}] {} exclude goes with header".format(index, what))
        names_list(spec["exclude"], what + " exclude", index)
    if "filters" in spec:
        if forms[0] != "column":
            raise ContractError("checks[{}] {} filters go with column".format(index, what))
        validate_filters("checks[{}] {}".format(index, what), spec["filters"])


def validate_declared(check, index):
    kind = check["kind"]
    common = {"kind", "id", "label", "table"} | set(NOTES) | (set() if kind in NO_ROWS else {"filters"})
    extra = set(check) - common - KIND_KEYS[kind]
    if extra:
        raise ContractError("checks[{}] {} does not accept: {}".format(index, kind, ", ".join(sorted(extra))))
    if kind == "unique_key":
        names_list(need(check, "columns"), "columns", index)
    elif kind == "sample_alignment":
        validate_source(need(check, "reference"), "reference", index)
        if ("key" in check) == bool(check.get("header_keys")):
            raise ContractError("checks[{}] sample_alignment needs a key column or header_keys: true, not both"
                                .format(index))
        if "key" in check and (not isinstance(check["key"], str) or not check["key"]):
            raise ContractError("checks[{}] key must be a nonempty column name".format(index))
        if "header_keys" in check and check["header_keys"] is not True:
            raise ContractError("checks[{}] header_keys must be true".format(index))
        if "exclude" in check:
            if not check.get("header_keys"):
                raise ContractError("checks[{}] exclude goes with header_keys".format(index))
            names_list(check["exclude"], "exclude", index)
        if "agree_on" in check:
            if "key" not in check or "column" not in check["reference"]:
                raise ContractError("checks[{}] agree_on needs a key column and a reference column".format(index))
            names_list(check["agree_on"], "agree_on", index)
    elif kind == "identifiers":
        validate_column("checks[{}] (identifiers)".format(index), check, "column", required=True)
        if "namespace" in check:
            validate_source(check["namespace"], "namespace", index)
    else:
        if not isinstance(need(check, "h5_path"), str) or not check["h5_path"].strip("/"):
            raise ContractError("checks[{}] h5_path must name a path in the file, such as X or "
                                "layers/counts".format(index))
        props = check.get("properties", {})
        if not isinstance(props, dict) or set(props) - set(PROPERTIES):
            raise ContractError("checks[{}] properties accepts only {}".format(index, ", ".join(sorted(PROPERTIES))))
        for name, value in props.items():
            if (isinstance(value, bool) != (PROPERTIES[name] is bool) or not isinstance(value, PROPERTIES[name])
                    or not math.isfinite(value)):  # NaN would make every `values > limit` False
                raise ContractError("checks[{}] property {} has an invalid value".format(index, name))
        if "sample_values" in check and (isinstance(check["sample_values"], bool)
                                         or not isinstance(check["sample_values"], int)
                                         or check["sample_values"] < 1):
            raise ContractError("checks[{}] sample_values must be a positive integer".format(index))


def validate_contract(contract, public=False):
    """Contract syntax the checks rely on; a bad value is a usage error, never a pass.

    Every type a check dereferences is constrained here, before any table is
    read; unknown keys are left alone.
    """
    if not isinstance(contract, dict):
        raise ContractError("contract must be a JSON object")
    if contract.get("schema") not in ACCEPTED_SCHEMAS:
        raise ContractError("contract schema must be " + SCHEMA)
    reject_unknown("contract", contract, CONTRACT_KEYS)
    if "table" in contract and (not isinstance(contract["table"], str) or not contract["table"]):
        raise ContractError("table must be a non-empty path string")
    validate_filters("", contract.get("filters", []))
    checks = contract.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ContractError("checks must be a non-empty list of check objects")
    ids = set()
    for index, check in enumerate(checks):
        where = "checks[{}]".format(index)
        if not isinstance(check, dict):
            fail(where, "must be an object")
        kind = check.get("kind")
        if not isinstance(kind, str) or kind not in CHECKS or (public and kind in INTERNAL_KINDS):
            raise ContractError("unknown check kind at {}: {}{}".format(
                where, json.dumps(kind), " (generated by --ledger only in this release)"
                if kind in INTERNAL_KINDS else ""))
        where = "{} ({})".format(where, kind)
        if "id" in check and (not isinstance(check["id"], str) or not check["id"]):
            fail(where, "'id' must be a non-empty string")
        ident = check.get("id", "checks[{}]".format(index))
        if ident in ids:
            raise ContractError("check id '{}' is used twice".format(ident))
        ids.add(ident)
        if kind in DECLARED:
            validate_declared(check, index)
        else:
            reject_unknown(where, check, CHECK_KEYS | KIND_KEYS[kind])
        if "table" in check and (not isinstance(check["table"], str) or not check["table"]):
            fail(where, "'table' must be a non-empty path string")
        if "label" in check and not isinstance(check["label"], str):
            fail(where, "'label' must be a string")
        validate_filters(where, check.get("filters", []))
        if kind == "schema":
            validate_columns(where, check, "columns", required=True)
        elif kind == "cohort":
            validate_column(where, check, "column")
            validate_levels(where, check)
            if "levels" in check and "column" not in check:
                fail(where, "'levels' needs 'column', the column whose levels they are")
            validate_count(where, check, "min_rows", 0)
            validate_count(where, check, "rows", 0)
            validate_columns(where, check, "no_missing", allow_single=True)
            if not any(k in check for k in ("column", "rows", "min_rows")) and not check.get("no_missing"):
                fail(where, "needs a column, row count, or no_missing columns")
        elif kind == "unit_of_replication":
            validate_column(where, check, "unit", required=True)
            validate_column(where, check, "group", required=True)
            validate_columns(where, check, "within", allow_single=True)
            validate_count(where, check, "min_units_per_group", 1)
            if "units_may_span_groups" in check and not isinstance(check["units_may_span_groups"], bool):
                fail(where, "'units_may_span_groups' must be true or false: {}".format(
                    json.dumps(check["units_may_span_groups"])))
            if "rows" in check and check["rows"] != "samples":
                fail(where, "'rows' may only be \"samples\" (a sample ledger): {}".format(
                    json.dumps(check["rows"])))
            validate_columns(where, check, "unit_scope", allow_single=True)
        elif kind == "pairing":
            validate_column(where, check, "unit", required=True)
            validate_column(where, check, "within", required=True)
            validate_levels(where, check)
            validate_columns(where, check, "unit_scope", allow_single=True)
            if "exact_levels" in check and not isinstance(check["exact_levels"], bool):
                fail(where, "'exact_levels' must be true or false")
            if check.get("exact_levels") and "levels" not in check:
                fail(where, "'exact_levels' needs 'levels'")
            validate_count(where, check, "min_levels", 2)
        elif kind == "unique":
            validate_columns(where, check, "columns", required=True)
        elif kind in ("batch_estimability", "paired_batch"):
            validate_columns(where, check, "batch", required=True,
                             allow_single=kind == "paired_batch")
            scopes = check.get("batch_scopes", {})
            if not isinstance(scopes, dict) or not all(
                    isinstance(k, str) and isinstance(v, list) and all(isinstance(c, str) for c in v)
                    for k, v in scopes.items()):
                fail(where, "'batch_scopes' must map batch columns to lists of columns")
            if kind == "paired_batch":
                validate_share(where, check)
                validate_levels(where, check)
                validate_column(where, check, "unit", required=True)
                validate_column(where, check, "within", required=True)
                validate_column(where, check, "group")
                validate_columns(where, check, "unit_scope", allow_single=True)
            elif len(as_list(check.get("batch"))) < 2:
                fail(where, "'batch' needs at least two columns (one column is batch_confounding)")
            if kind == "batch_estimability":
                validate_column(where, check, "contrast", required=True)
        elif kind == "nesting":
            validate_columns(where, check, "levels", required=True)
            if len(as_list(check.get("levels"))) < 2:
                fail(where, "'levels' needs at least two columns, coarse to fine")
            if "local_labels" in check and not isinstance(check["local_labels"], bool):
                fail(where, "'local_labels' must be true or false: {}".format(
                    json.dumps(check["local_labels"])))
        elif kind == "batch_confounding":
            validate_column(where, check, "batch", required=True)
            validate_column(where, check, "contrast", required=True)
            validate_columns(where, check, "batch_scope", allow_single=True)
            validate_share(where, check)


def validate_share(where, check):
    if "max_share" in check:
        share = check["max_share"]
        if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 < share <= 1:
            fail(where, "max_share must be a number above 0 and at most 1, as a "
                        "share (0.7 for 70%): {}".format(json.dumps(share)))

CHECKS = {
    "schema": check_schema,
    "cohort": check_cohort,
    "unit_of_replication": check_unit,
    "pairing": check_pairing,
    "batch_confounding": check_batch,
    "unique": check_unique,
    "nesting": check_nesting,
    "batch_estimability": check_estimability,
    "paired_batch": check_paired_batch,
    "unique_key": check_unique_key,
    "sample_alignment": check_sample_alignment,
    "identifiers": check_identifiers,
    "h5ad_layer": check_h5ad_layer,
}


def referenced_columns(check):
    keys = ["column", "unit", "group", "batch", "contrast", "key"]
    cols = [check[k] for k in keys if k in check and isinstance(check[k], str)]
    cols += as_list(check.get("within")) + as_list(check.get("no_missing")) + as_list(check.get("agree_on"))
    cols += as_list(check.get("unit_scope")) + as_list(check.get("batch_scope"))
    if check.get("kind") in ("batch_estimability", "paired_batch"):
        cols += as_list(check.get("batch"))
        for scope in (check.get("batch_scopes") or {}).values():
            cols += as_list(scope)
    if check.get("kind") in ("unique", "nesting", "unique_key"):
        cols += as_list(check.get("columns")) + as_list(check.get("levels"))
    return cols


def filter_columns(filters):
    return [rule.get("column") for rule in filters]

RELAXATIONS = ("units_may_span_groups",)
# Kinds that warn and never block in this release, until proven on real
# ledgers: paired_batch.
ADVISORY_KINDS = ("paired_batch",)
# Kinds only ledger mode generates: a hand-written --contract may not use
# them, so v1 contracts stay portable across checker versions.
INTERNAL_KINDS = ("paired_batch",)


def advisory(alerts):
    """The same findings as warnings: reported, never blocking."""
    out = []
    for a in alerts:
        if a["blocking"]:
            a = dict(a, blocking=False, severity="warning")
        out.append(a)
    return out


def relaxations(check):
    """The check's settings that switch off a block, as the result file and the output name them."""
    found = [k for k in RELAXATIONS if check.get(k)]
    # `rows` is a cohort's row count; only on a unit check does it allow repeated units.
    if check["kind"] == "unit_of_replication" and check.get("rows") == "samples":
        found.append("rows: samples")
    return found


def table_inputs(check, table, path, base_dir):
    found = [{"role": "table", "path": table, "resolved": path}]
    for role in ("reference", "namespace"):
        if role in check:
            found.append({"role": role, "path": check[role]["path"],
                          "resolved": resolve(base_dir, check[role]["path"])})
    return found


def run_contract(contract, base_dir, inputs=None):
    """Return (per-check summaries, alerts); `inputs`, when a list, receives every file the checks name."""
    validate_contract(contract)
    summaries, alerts = [], []
    cache = {}
    plan = []
    for index, check in enumerate(contract["checks"]):
        kind = check["kind"]
        table = check.get("table", contract.get("table"))
        if not table:
            raise ContractError("checks[{}] has no table".format(index))
        if kind == "h5ad_layer" and not table.lower().endswith(".h5ad"):
            raise ContractError("checks[{}] h5ad_layer needs an .h5ad table".format(index))
        if kind == "sample_alignment" and check.get("header_keys") and table.lower().endswith(".h5ad"):
            raise ContractError("checks[{}] header_keys needs a CSV or TSV table".format(index))
        if kind == "sample_alignment" and \
                os.path.realpath(resolve(base_dir, check["reference"]["path"])) == \
                os.path.realpath(resolve(base_dir, table)) and \
                check["reference"].get("column") == check.get("key") and \
                bool(check["reference"].get("header")) == bool(check.get("header_keys")):
            raise ContractError("checks[{}] sample_alignment compares the table with itself; the reference "
                                "must be an independent file".format(index))
        # h5ad_layer reads no rows, so neither the contract's filters nor columns apply to it
        filters = [] if kind in NO_ROWS else contract.get("filters", []) + check.get("filters", [])
        path = table if os.path.isabs(table) else os.path.join(base_dir, table)
        named = filter_columns(filters) + ([] if kind in ("schema",) + NO_ROWS else referenced_columns(check))
        plan.append((index, check, kind, table, filters, path, named))
    wanted = defaultdict(set)  # an .h5ad's obs is read only for the columns the contract names
    for _, _, _, _, _, path, named in plan:
        wanted[path].update(named)
    budget = None  # shared by the advisory checks, started at the first one
    for index, check, kind, table, filters, path, named in plan:
        label = "checks[{}] {}".format(index, check.get("label", kind))
        found = []
        if kind in ADVISORY_KINDS:
            budget = budget or _AdvisoryBudget()
            if budget.exhausted():
                skipped = alert(kind, "skipped: the time this run allows advisory checks is used "
                                      "up", False)
                skipped.update(check=label, table=table, rows_checked=0)
                summaries.append({"check": label, "kind": kind, "table": table, "rows_checked": 0,
                                  "status": "warn", "relaxations": [], "message": skipped["message"],
                                  "id": check.get("id", "checks[{}]".format(index)), "runnable": "time_budget"})
                alerts.append(skipped)
                continue
            check = dict(check, _budget=budget)
        rows_checked = 0
        ctx = {"base_dir": base_dir, "path": path, "table": table}
        if inputs is not None:
            inputs.extend(table_inputs(check, table, path, base_dir))
        if not os.path.isfile(path):
            found.append(alert("schema", "the table the plan names does not exist", True,
                               observed="not found: " + table, cause="table_missing"))
            columns, rows = [], []
        elif kind in NO_ROWS:
            found.extend(CHECKS[kind](check, [], [], ctx))
        else:
            if path not in cache:
                try:
                    cache[path] = read_table(path, wanted[path])
                except (TableGap, TableShapeError) as error:
                    cache[path] = error
            if isinstance(cache[path], TableGap):
                found.append(alert(kind, "the table cannot be read, so this check did not run", False,
                                   observed=str(cache[path]), gap=True, cause=gap_cause(cache[path])))
                columns, rows, unreadable = [], [], {}
            elif isinstance(cache[path], TableShapeError):
                found.append(alert("schema", "the table is malformed, so no check on it can be trusted", True,
                                   observed=str(cache[path]), cause="table_malformed"))
                columns, rows, unreadable = [], [], {}
            else:
                columns, rows, unreadable = cache[path]
            absent = sorted({c for c in named if c not in columns}) if columns else []
            if absent:
                found.append(alert("schema", "columns this check or its filters name are absent", True,
                                   observed="missing: " + ", ".join(absent), cause="columns_absent"))
            gaps = sorted({c for c in named if c in unreadable})
            if gaps:
                found.append(alert(kind, "columns this check or its filters name cannot be read, so "
                                         "this check did not run", False, gap=True, cause="columns_unreadable",
                                   evidence=["{}: {}".format(c, unreadable[c]) for c in gaps]))
        if not found and kind not in NO_ROWS:
            # Filter columns are scanned on every row, since a variant spelling
            # silently escapes the filter; the check's own columns only on the
            # rows the filters keep, since excluded rows are outside the check.
            found.extend(spelling_variants(rows, sorted(set(filter_columns(filters))), kind))
        if not found and kind not in NO_ROWS:
            rows, filter_warnings = apply_filters(rows, filters, columns, kind)
            found.extend(filter_warnings)
            rows_checked = len(rows)
            identity = [check[k] for k in ("column", "unit", "group", "batch", "contrast")
                        if k in check and isinstance(check[k], str)]
            identity += as_list(check.get("key")) + as_list(check.get("agree_on"))
            if kind in ("batch_estimability", "paired_batch"):
                identity += as_list(check.get("batch"))
            identity += as_list(check.get("within")) + as_list(check.get("unit_scope"))
            if kind in ("unique", "nesting", "unique_key"):
                identity += as_list(check.get("columns")) + as_list(check.get("levels"))
            found.extend(spelling_variants(rows, sorted(set(identity)), kind))
            # Parents that qualify a local batch label (of the batch columns
            # this check uses) are part of its identity. Checked from this
            # release, so a variant spelling warns rather than blocking a
            # contract that passed before.
            parents = as_list(check.get("batch_scope"))
            scopes = check.get("batch_scopes") or {}
            for column in as_list(check.get("batch")):
                parents += as_list(scopes.get(column))
            found.extend(advisory(spelling_variants(rows, sorted(set(parents) - set(identity)), kind)))
            if not rows:
                found.append(alert(kind, "no rows left after filters; the check would pass vacuously", True,
                                   expected=">= 1 row", cause="no_rows",
                                   observed="0 of {} rows".format(len(cache[path][1])),
                                   evidence=[json.dumps(f, sort_keys=True) for f in filters]))
            if rows or kind == "schema":
                found.extend(CHECKS[kind](check, columns, rows, ctx))
            if kind in ADVISORY_KINDS:
                found = [a for a in found if a["kind"] != kind] + \
                    advisory([a for a in found if a["kind"] == kind])
        for record in found:
            record["check"] = label
            record["table"] = table
            record["rows_checked"] = rows_checked
        status = "block" if any(a["blocking"] for a in found) else \
            "gap" if any(a["severity"] == "gap" for a in found) else ("warn" if found else "pass")
        summary = {"check": label, "kind": kind, "table": table, "rows_checked": rows_checked,
                   "status": status, "relaxations": relaxations(check),
                   "id": check.get("id", "checks[{}]".format(index)),
                   "runnable": next((a["cause"] for a in found if a.get("cause")), "ran"),
                   "message": "; ".join(a["message"] for a in found) or "passed on {} rows".format(rows_checked)}
        if kind in KIND_NOTES:
            summary["note"] = KIND_NOTES[kind]
        if kind == "batch_confounding" and rows_checked:
            summary["cross_table"] = cross_table(
                check, scoped(rows, check["batch"], as_list(check.get("batch_scope"))))
        summaries.append(summary)
        alerts.extend(found)
    return summaries, alerts

LEDGER_SCHEMA = "lucid-lab.sample_ledger.v1"
# Ledgers written under either older name run unchanged.
ACCEPTED_LEDGER_SCHEMAS = (LEDGER_SCHEMA, "mycelium.sample_ledger.v1", "mycelium-extra.sample_ledger.v1")
LEDGER_KEYS = {"schema", "file", "sample_id", "group", "unit_of_replication", "nesting",
               "local_labels", "batch", "pairing"} | set(NOTES)


def ledger_contract(spec, spec_dir):
    """The contract a sample ledger implies.

    The ledger (one row per sample) is checked for what holds at ingest:
    unique sample ids, the declared nesting of replication levels, at least
    two distinct replication units per group (`rows: samples`, since several
    samples per unit are expected), each crossed batch variable against the
    group, and the declared pairing. Whether rows are independent units is a
    question about the modeled table, so the emitted contract tells the
    analysis to point its replication check there.
    """
    if not isinstance(spec, dict):
        raise ContractError("the ledger spec must be a JSON object")
    if spec.get("schema") not in ACCEPTED_LEDGER_SCHEMAS:
        raise ContractError("ledger schema must be " + LEDGER_SCHEMA)
    reject_unknown("ledger", spec, LEDGER_KEYS)
    for key in ("file", "sample_id", "group", "unit_of_replication"):
        if not isinstance(spec.get(key), str) or not spec[key]:
            raise ContractError("ledger '{}' must be a non-empty string".format(key))
    nesting = spec.get("nesting") or []
    batch = spec.get("batch") or []
    for key, value in (("nesting", nesting), ("batch", batch)):
        if not isinstance(value, list) or not all(isinstance(c, str) and c for c in value):
            raise ContractError("ledger '{}' must be a list of column names".format(key))
    unit = spec["unit_of_replication"]
    if nesting and unit not in nesting:
        raise ContractError("ledger unit_of_replication '{}' must be one of the nesting levels".format(unit))
    local = spec.get("local_labels", False)
    if not isinstance(local, bool):
        raise ContractError("ledger 'local_labels' must be true or false")
    if nesting:
        at_or_below = nesting[nesting.index(unit):]
        clash = [c for c in batch if c in at_or_below]
        if clash:
            raise ContractError(
                "ledger batch column '{}' is a replication level at or below the unit of "
                "replication, so it is nested in the group by construction; list a crossed "
                "batch variable (a calendar date, a sequencing run) in 'batch' and keep "
                "nested preparation instances in 'nesting'".format(clash[0]))
    group = spec["group"]
    scope = nesting[:nesting.index(unit)] if (local and nesting) else []
    pairing = spec.get("pairing")
    if pairing is not None:
        if not isinstance(pairing, dict) or set(pairing) - {"unit", "within", "levels"} or \
                not all(isinstance(pairing.get(k), str) and pairing[k] for k in ("unit", "within")):
            raise ContractError("ledger 'pairing' must be {\"unit\": ..., \"within\": ..., "
                                "\"levels\": [...]} or null")
        if "levels" in pairing and (not isinstance(pairing["levels"], list) or
                                    not all(is_scalar(v) for v in pairing["levels"]) or
                                    len(distinct_levels(pairing["levels"])) < 2):
            # Distinct as the table compares them: ["A", "A"] is one level.
            raise ContractError("ledger pairing 'levels' must list at least two distinct "
                                "expected levels")
    table = spec["file"] if os.path.isabs(spec["file"]) else os.path.join(spec_dir, spec["file"])
    named = [spec["sample_id"], group] + nesting + batch
    if unit not in named:
        named.append(unit)
    checks = [
        {"kind": "schema", "columns": sorted(set(named), key=named.index)},
        {"kind": "unique", "columns": [spec["sample_id"]]},
    ]
    if len(nesting) >= 2:
        checks.append({"kind": "nesting", "levels": nesting, "local_labels": local})
    unit_check = {"kind": "unit_of_replication", "unit": unit, "group": group, "rows": "samples",
                  "note": "on the ledger: distinct units per group. In the analysis contract, "
                          "point this check (dropping rows), the pairing check and the batch "
                          "checks at the modeled table, so rows the model drops are counted"}
    if scope:
        unit_check["unit_scope"] = scope
    # Cross-group reuse only when the declared pairing verifies that same unit
    # across the group column itself.
    if pairing and pairing["unit"] == unit and pairing["within"] == group:
        unit_check["units_may_span_groups"] = True
    checks.append(unit_check)
    def ancestors(column):
        # Local labels are qualified by the levels above them.
        if local and column in nesting:
            return nesting[:nesting.index(column)]
        return []

    for column in batch:
        batch_check = {"kind": "batch_confounding", "batch": column, "contrast": group}
        if ancestors(column):
            batch_check["batch_scope"] = ancestors(column)
        checks.append(batch_check)
    if len(batch) >= 2:
        joint = {"kind": "batch_estimability", "batch": batch, "contrast": group,
                 "note": "for an analysis that adjusts for all of these batch terms"}
        scopes = {column: ancestors(column) for column in batch if ancestors(column)}
        if scopes:
            joint["batch_scopes"] = scopes
        checks.append(joint)
    if pairing:
        # A declared pairing needs both sides on whatever table it runs on.
        pair_check = {"kind": "pairing", "unit": pairing["unit"], "within": pairing["within"],
                      "min_levels": 2}
        spans = pairing["unit"] == unit and pairing["within"] == group
        if pairing.get("levels"):
            pair_check["levels"] = distinct_levels(pairing["levels"])
            if spans:
                # The pairing licenses units in several groups, so it must
                # hold for exactly the declared groups, on whatever table the
                # pairing check is pointed at (the modeled one included).
                pair_check["exact_levels"] = True
        if ancestors(pairing["unit"]):
            pair_check["unit_scope"] = ancestors(pairing["unit"])
        checks.append(pair_check)
        # Batch against the within-unit contrast: one check per batch column,
        # and all of them together, as for batch against the group above.
        for columns in [[c] for c in batch] + ([batch] if len(batch) >= 2 else []):
            # Blocking stays exact; max_share warns when most pairs are
            # split in step with the contrast, so it rests on a few units.
            paired = {"kind": "paired_batch", "unit": pairing["unit"],
                      "within": pairing["within"], "batch": columns, "max_share": 0.5}
            if pairing["within"] != group:
                paired["group"] = group
            if ancestors(pairing["unit"]):
                paired["unit_scope"] = ancestors(pairing["unit"])
            scopes = {column: ancestors(column) for column in columns if ancestors(column)}
            if scopes:
                paired["batch_scopes"] = scopes
            if pairing.get("levels"):
                paired["levels"] = distinct_levels(pairing["levels"])
            if len(columns) >= 2:
                paired["note"] = "for a paired analysis that adjusts for all of these batch terms"
            checks.append(paired)
    return {"schema": SCHEMA, "table": table, "checks": checks,
            "note": "generated from the sample ledger spec; extend it in the analysis "
                    "contract (filters, the modeled table), never loosen it"}


def render(summaries, alerts):
    blocking = sum(a["blocking"] for a in alerts)
    gaps = sum(a["severity"] == "gap" for a in alerts)
    lines = ["{} checks; {} blocking alerts, {} warnings{}.".format(
        len(summaries), blocking, len(alerts) - blocking - gaps, ", {} gaps".format(gaps) if gaps else "")]
    for summary in summaries:
        line = "{:5} {} ({} rows)".format(summary["status"].upper(), summary["check"], summary["rows_checked"])
        if summary["relaxations"]:
            line += "  relaxed: " + ", ".join(summary["relaxations"])
        lines.append(line)
        if "note" in summary:
            lines.append("    note: " + summary["note"])
        if "cross_table" in summary:
            lines.append("    rows by batch and contrast level (share of the level):")
            lines.extend("      " + row for row in render_cross_table(summary["cross_table"]))
        for a in (a for a in alerts if a["check"] == summary["check"]):
            label = "BLOCK" if a["blocking"] else ("GAP  " if a["severity"] == "gap" else "warn:")
            lines.append("    {} {}".format(label, a["message"]))
            for key in ("expected", "observed"):
                if key in a:
                    lines.append("      {}: {}".format(key, a[key]))
            for item in a.get("evidence", []):
                lines.append("      - " + item)
    return "\n".join(lines)


def refuse_input_alias(destination, inputs):
    """Refuse an --emit-contract destination that names an input: the ledger
    spec or its sample table, directly or through a symlink or hard link.
    Writing there would destroy the input the contract describes."""
    dest_real = os.path.realpath(destination)
    for source in inputs:
        same = os.path.realpath(source) == dest_real
        if not same and os.path.exists(destination) and os.path.exists(source):
            try:
                same = os.path.samefile(destination, source)
            except OSError:
                same = False
        if same:
            raise ContractError("--emit-contract {} is the same file as the input {}; choose a "
                                "new path such as analysis/<name>/data_contract.json".format(
                                    destination, source))


def _write_exclusive(path, text, exists):
    """Create `path` only if no file (or link) has that name, then write
    `text` into it and fsync. A partial file left by a failed write is
    removed: it is this call's own file, since the exclusive create proved
    nothing else had the name."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except FileExistsError:
        raise exists
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def write_atomic_json(path, document, replace=True):
    """Write through a temporary file in the destination's directory and
    replace: a failure leaves the old file (or none), never a truncated one.
    With replace=False the file is published only if `path` still does not
    exist (a hard link fails on an existing name), so a file created since
    the caller looked is never clobbered. Without hard links the file is
    created exclusively (O_CREAT|O_EXCL) and written in place: never a
    check-then-replace, which could clobber a file published in between."""
    text = json.dumps(document, indent=2) + "\n"
    # The directory the OS will publish into: resolved without collapsing
    # `..` lexically first (`out/latest/../c.json` under a symlinked
    # `latest` is not out/c.json), so the replace stays in one directory.
    directory = os.path.realpath(os.path.dirname(path) or os.curdir)
    fd, tmp = tempfile.mkstemp(prefix=".{}.".format(os.path.basename(path)), suffix=".tmp",
                               dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        # A replaced file keeps its own mode (a 0600 contract stays 0600);
        # a new one gets what open() would create under the umask, not
        # mkstemp's 0600.
        mode = None
        if replace:
            try:
                existing = os.stat(path)
            except OSError:
                existing = None
            if existing is not None and stat.S_ISREG(existing.st_mode):
                mode = stat.S_IMODE(existing.st_mode)
        if mode is None:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        if replace:
            os.replace(tmp, path)
        else:
            exists = ContractError("--emit-contract {} already exists; nothing was written. Pass "
                                   "--overwrite to replace it, or choose a new path".format(path))
            try:
                os.link(tmp, path)
            except FileExistsError:
                raise exists
            except OSError:
                # A filesystem without hard links: os.replace would clobber a
                # file another process published after any existence check,
                # so create the destination exclusively and write into it.
                _write_exclusive(path, text, exists)
            os.unlink(tmp)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

HASH_LIMIT = 1 << 30


def file_identity(path):
    """sha256 of the bytes, or a stated weaker identity; read after the checks, so a file changed during the run
    is described as it ended (ponytail: hash before and after if a concurrent writer ever matters)."""
    try:
        if not os.path.isfile(path):
            return {"sha256": None, "identity": "absent"}
        info = os.stat(path)
        if info.st_size > HASH_LIMIT:
            return {"sha256": None, "identity": "size+mtime_ns", "size": info.st_size,
                    "mtime_ns": info.st_mtime_ns}
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return {"sha256": digest.hexdigest(), "identity": "sha256", "size": info.st_size}
    except OSError as error:
        return {"sha256": None, "identity": "unavailable: {}".format(error)}


def exit_code(alerts):
    if any(a["blocking"] for a in alerts):
        return 2
    return 3 if any(a["severity"] == "gap" for a in alerts) else 0


def build_result(contract_path, root, contract_bytes, summaries, alerts, inputs, code, error=None):
    """The machine-readable result: identities, each check's own status and message, and whether it could run."""
    seen, tables = set(), []
    for item in inputs:
        if (item["role"], item["resolved"]) not in seen:
            seen.add((item["role"], item["resolved"]))
            tables.append(dict(item, resolved=os.path.abspath(item["resolved"]), **file_identity(item["resolved"])))
    checks = []
    for summary in summaries:
        record = dict((k, summary[k]) for k in ("id", "check", "kind", "status", "runnable", "message", "table",
                                                "rows_checked", "relaxations", "note") if k in summary)
        record["alerts"] = [a for a in alerts if a["check"] == summary["check"]]
        checks.append(record)
    not_run = [c["id"] for c in checks if c["runnable"] != "ran"]
    worst = "error" if error else ("block" if code == 2 else "gap" if code == 3 else
                                   "warn" if alerts else "pass")
    return {
        "schema": RESULT_SCHEMA,
        "contract": {"path": os.path.abspath(contract_path),
                     "sha256": hashlib.sha256(contract_bytes).hexdigest() if contract_bytes is not None else None},
        "root": os.path.abspath(root),
        "tables": tables,
        "checks": checks,
        "exit_code": code,
        "status": worst,
        # "ran" means the check's own logic executed; a table or reader that was missing is not a pass
        "runnable": "contract_error" if error else ("incomplete" if not_run else "all_ran"),
        "not_run": not_run,
        "error": error,
    }


def write_result(path, result):
    tmp = None
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=os.path.dirname(os.path.abspath(path)),
                                         delete=False) as handle:
            tmp = handle.name
            json.dump(result, handle, indent=1, sort_keys=True)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)

# ---------------------------------------------------------------- descriptive profile

PROFILE_REQUEST = "lucid-lab.data-profile-request.v1"
ACCEPTED_PROFILE_REQUESTS = (PROFILE_REQUEST, "mycelium-extra.data-profile-request.v1")
PROFILE_RESULT = "lucid-lab.data-profile.v1"
PROFILE_KEYS = {"schema", "table", "unit_key", "row_key", "group_by", "missingness_columns",
                "max_rows_inspected", "max_groups", "small_cell_suppression"}
# name: (smallest, largest, default). Resource and privacy limits, not scientific thresholds.
PROFILE_LIMITS = {"max_rows_inspected": (1, 5000000, 250000), "max_groups": (1, 1000, 24),
                  "small_cell_suppression": (1, 1000, 5)}
PROFILE_NOT_ESTABLISHED = ["eligibility or correctness of the identifiers", "biological plausibility",
                           "that any expectation the plan makes holds", "statistical inference"]


def read_profile_spec(path):
    """The request as a dict with every limit filled in; anything else is a usage error."""
    try:
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
    except (OSError, ValueError) as error:
        raise ContractError("cannot read the profile spec: {}".format(error))
    if not isinstance(spec, dict) or spec.get("schema") not in ACCEPTED_PROFILE_REQUESTS:
        raise ContractError("the profile spec must be an object with schema '{}'".format(PROFILE_REQUEST))
    unknown = sorted(set(spec) - PROFILE_KEYS)
    if unknown:
        raise ContractError("unknown profile spec key(s): {}".format(", ".join(unknown)))
    if not isinstance(spec.get("table"), str) or not spec["table"]:
        raise ContractError("the profile spec needs a 'table' path")
    for name in ("unit_key", "row_key"):
        if spec.get(name) is not None and (not isinstance(spec[name], str) or not spec[name]):
            raise ContractError("'{}' must be a column name".format(name))
    for name in ("group_by", "missingness_columns"):
        value = spec.get(name, [])
        if not isinstance(value, list) or not all(isinstance(c, str) and c for c in value) or len(set(value)) != len(value):
            raise ContractError("'{}' must be a list of distinct column names".format(name))
        if name == "group_by" and len(value) > 4:
            raise ContractError("'group_by' takes at most 4 columns")
        if name == "group_by" and {spec.get("unit_key"), spec.get("row_key")} & set(value):
            raise ContractError("'group_by' cannot name the unit or row key: its values identify individuals")
        spec[name] = value
    for name, (low, high, default) in PROFILE_LIMITS.items():
        value = spec.get(name, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ContractError("'{}' must be an integer from {} to {}".format(name, low, high))
        spec[name] = value
    return spec


def profile_table(path, spec):
    """Stream a CSV/TSV once, with the strict settings of read_table, and keep only bounded aggregates."""
    lower = path.lower()
    if lower.endswith(".h5ad"):
        raise TableGap("an .h5ad obs table cannot be read within a row budget here; export obs to CSV or TSV")
    if lower.endswith(".csv"):
        delimiter = ","
    elif lower.endswith(TAB_SEPARATED):
        delimiter = "\t"
    else:
        raise TableGap("unsupported table format '{}'; export it to CSV or TSV".format(
            os.path.splitext(path)[1] or path))
    group_by, miss = spec["group_by"], spec["missingness_columns"]
    unit_key, row_key = spec.get("unit_key"), spec.get("row_key")
    wanted = group_by + miss + [c for c in (unit_key, row_key) if c]
    rows, partial = 0, False
    groups, overflow = Counter(), False
    group_missing = {c: Counter() for c in miss}
    missing = Counter()
    units, row_keys = set(), set()
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            reader = csv.reader(handle, delimiter=delimiter, strict=True)
            columns = next(reader, None)
            if columns is None:
                raise TableGap("the table is empty")
            named = [c for c in columns if c.strip()]
            if len(set(named)) != len(named):
                raise TableGap("the table has duplicate column headers")
            absent = [c for c in wanted if c not in columns]
            if absent:
                raise TableGap("column(s) absent from the table: {}".format(", ".join(absent)))
            at = {c: columns.index(c) for c in wanted}
            for record in reader:
                if len(record) > len(columns):
                    raise TableShapeError("line {} has more fields than the header, so its values cannot be "
                                          "assigned to columns".format(reader.line_num))
                if not any(field.strip() for field in record):
                    continue
                if rows >= spec["max_rows_inspected"]:
                    partial = True
                    break
                rows += 1
                record = record + [""] * (len(columns) - len(record))
                group = tuple(record[at[c]] for c in group_by)
                if group_by and not overflow:
                    groups[group] += 1
                    if len(groups) > spec["max_groups"]:
                        groups, overflow = Counter(), True
                for column in miss:
                    if is_missing(record[at[column]]):
                        missing[column] += 1
                        if group_by and not overflow:
                            group_missing[column][group] += 1
                if unit_key and not is_missing(record[at[unit_key]]):
                    units.add(record[at[unit_key]].strip())
                if row_key and not is_missing(record[at[row_key]]):
                    row_keys.add(record[at[row_key]].strip())
    except UnicodeDecodeError as error:
        raise TableGap("the table is not valid UTF-8 (byte {} at offset {})".format(
            error.object[error.start:error.start + 1], error.start))
    except csv.Error as error:
        raise TableShapeError("line {} cannot be parsed ({}), so later rows may be missing or merged".format(
            reader.line_num, error))
    return {"rows": rows, "partial": partial, "groups": groups, "overflow": overflow, "missing": missing,
            "group_missing": group_missing, "units": len(units) if unit_key else None,
            "row_keys": len(row_keys) if row_key else None}


def profile_result(spec, stats, error=None):
    """The lucid-lab.data-profile.v1 record. Counts below the suppression limit are never named."""
    limit = spec["small_cell_suppression"]
    result = {"schema": PROFILE_RESULT, "table": spec["table"], "not_established": PROFILE_NOT_ESTABLISHED}
    if error:
        result.update(inspection="unavailable", reason=error)
        return result
    partial = stats["partial"]
    result["inspection"] = "partial" if partial else "complete"
    result["coverage"] = {"rows_inspected": stats["rows"], "rows_total": None if partial else stats["rows"],
                          "rows_total_basis": "row budget reached" if partial else "fully_read",
                          "max_rows_inspected": spec["max_rows_inspected"]}
    descriptive = {"distinct_units_inspected": stats["units"], "distinct_row_keys_inspected": stats["row_keys"]}
    privacy = {"small_cell_suppression": limit, "applied": False, "identifiable_rows_exported": False}
    groups = stats["groups"]
    if spec["group_by"]:
        if stats["overflow"]:
            descriptive["group_counts"] = None
            descriptive["group_counts_omitted"] = "more than {} groups".format(spec["max_groups"])
        elif stats["units"] and stats["units"] > 1 and len(groups) == stats["units"]:
            descriptive["group_counts"] = None  # one group per unit: the labels are identifiers in disguise
            descriptive["group_counts_omitted"] = "there is one group per unit"
            privacy["applied"] = True
        elif any(n < limit for n in groups.values()):
            # One hidden cell is recoverable from the total and a shown cell, so hide the whole breakdown.
            descriptive["group_counts"] = None
            descriptive["group_counts_omitted"] = "a group is smaller than {}".format(limit)
            privacy["applied"] = True
        else:
            descriptive["group_counts"] = [dict(zip(spec["group_by"], key), count=n) for key, n in sorted(groups.items())]
    descriptive["missingness"] = []
    rows = stats["rows"]
    for column in spec["missingness_columns"]:
        m = stats["missing"][column]
        if (0 < m < limit) or (0 < (rows - m) < limit):
            entry = {
                "column": column,
                "inspected": rows,
                "missing": None,
                "missing_omitted": "a count or complement is smaller than {}".format(limit),
            }
            privacy["applied"] = True
        else:
            entry = {"column": column, "inspected": rows, "missing": m}
            by_group = stats["group_missing"][column]
            if spec["group_by"] and descriptive.get("group_counts") is not None:
                if any((0 < by_group[k] < limit) or (0 < (groups[k] - by_group[k]) < limit) for k in groups):
                    entry["by_group"] = None
                    entry["by_group_omitted"] = "a count or complement is smaller than {}".format(limit)
                    privacy["applied"] = True
                else:
                    entry["by_group"] = [dict(zip(spec["group_by"], key), missing=by_group[key]) for key in sorted(groups)]
        descriptive["missingness"].append(entry)
    result["descriptive"], result["privacy"] = descriptive, privacy
    return result


def render_profile(result):
    """About ten lines of text; never a pass or fail word."""
    unit = "descriptive, not a validation result"
    if result["inspection"] == "unavailable":
        return "DATA REALITY \u00b7 {}\nTable    {}\nCoverage unavailable: {}\nNot established: {}".format(
            unit, result["table"], result["reason"], "everything about this table")
    cov, desc = result["coverage"], result["descriptive"]
    lines = ["DATA REALITY \u00b7 {}{}".format(unit, "; PARTIAL" if result["inspection"] == "partial" else ""),
             "Table    {}".format(result["table"])]
    if result["inspection"] == "complete":
        lines.append("Coverage complete: {0} of {0} rows read".format(cov["rows_inspected"]))
    else:
        lines.append("Coverage {} rows inspected; row budget reached; total rows not established".format(cov["rows_inspected"]))
    if desc["distinct_units_inspected"] is not None:
        lines.append("Units    {} distinct unit key values (among inspected rows)".format(desc["distinct_units_inspected"]))
    if "group_counts" in desc:
        if desc["group_counts"] is None:
            lines.append("Groups   omitted: {}".format(desc["group_counts_omitted"]))
        else:
            lines.append("Groups   " + "; ".join("{} {}".format(" / ".join(str(v) for k, v in g.items() if k != "count"), g["count"])
                                                for g in desc["group_counts"]) + (" (inspected rows only)" if result["inspection"] == "partial" else ""))
    for entry in desc["missingness"]:
        if entry["missing"] is None:
            line = "Missing  {}: omitted ({})".format(
                entry["column"], entry.get("missing_omitted", "small cell"))
        else:
            line = "Missing  {}: {} / {}".format(entry["column"], entry["missing"], entry["inspected"])
            if entry.get("by_group"):
                line += "; " + ", ".join("{} {}".format(" / ".join(str(v) for k, v in g.items() if k != "missing"), g["missing"])
                                         for g in entry["by_group"])
            elif "by_group_omitted" in entry:
                line += "; by-group breakdown omitted ({})".format(entry["by_group_omitted"])
        lines.append(line)
    lines.append("Not established: " + ", ".join(result["not_established"]))
    return "\n".join(lines)


def profile_main(argv):
    parser = argparse.ArgumentParser(prog="data_contract_check.py --profile-only",
                                     description="Describe a table's size, groups and missing values, read-only. Not a check.")
    parser.add_argument("--profile-only", action="store_true", required=True)
    parser.add_argument("--profile-spec", required=True, help="path to the profile request JSON")
    parser.add_argument("--root", "--repo", dest="root", default=".", help="directory a relative table path resolves from")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        spec = read_profile_spec(args.profile_spec)
    except ContractError as caught:
        print("profile error: {}".format(caught), file=sys.stderr)
        return 1
    try:
        result = profile_result(spec, profile_table(resolve(args.root, spec["table"]), spec))
    except (TableGap, TableShapeError, OSError) as caught:
        result = profile_result(spec, None, error=str(caught))
    if args.json:
        json.dump(result, sys.stdout, indent=1)
        print()
    else:
        print(render_profile(result))
    return 3 if result["inspection"] == "unavailable" else 0


def main(argv=None):
    wanted = sys.argv[1:] if argv is None else argv
    if "--profile-only" in wanted:
        return profile_main(wanted)  # a separate parser: ordinary usage text is untouched
    parser = argparse.ArgumentParser(prog="data_contract_check.py",
                                     description="Check a plan's data assumptions against a sample-level table, read-only.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--contract", help="path to the contract JSON")
    source.add_argument("--ledger", help="path to a sample ledger spec (samples.ledger.json)")
    parser.add_argument("--root", "--repo", dest="root", default=".", help="directory relative table paths resolve from")
    parser.add_argument("--emit-contract", default=None,
                        help="with --ledger: also write the generated contract here (a new "
                             "file, unless --overwrite)")
    parser.add_argument("--overwrite", action="store_true",
                        help="with --emit-contract: replace an existing destination contract")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--result-json", metavar="PATH",
                        help="also write a machine-readable result (identities, per-check status, exit code) here")
    args = parser.parse_args(argv)
    if args.emit_contract and not args.ledger:
        print("contract error: --emit-contract needs --ledger", file=sys.stderr)
        return 1
    if args.overwrite and not args.emit_contract:
        print("contract error: --overwrite needs --emit-contract", file=sys.stderr)
        return 1
    source_path = args.ledger or args.contract
    contract, contract_bytes, emitted, table = None, None, None, None
    summaries, alerts, inputs, error = [], [], [], None
    try:
        with open(os.path.realpath(source_path) if args.ledger else source_path, "rb") as handle:
            contract_bytes = handle.read()  # once: a process substitution cannot be read twice
        loaded = json.loads(contract_bytes.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
        if args.ledger:
            # Paths are resolved with realpath on the joined, un-normalized
            # text, never normpath/abspath first: the OS resolves a symlink
            # before a following `..` (`latest/../x` under `latest ->
            # snapshot/staging` is snapshot/x), and lexical collapsing would
            # name another file than the one read or written.
            ledger_path = os.path.realpath(args.ledger)
            # The table is relative to the directory the ledger was named
            # from (a symlinked ledger keeps its link's directory).
            contract = ledger_contract(
                loaded, os.path.realpath(os.path.dirname(args.ledger) or os.curdir))
            # One resolved table path for reading, the checks, the alias
            # guard, and the emitted contract.
            table = os.path.realpath(contract["table"])
            contract["table"] = table
            if args.emit_contract:
                emitted = dict(contract)
                # Advisory kinds run in ledger mode but stay out of the v1
                # export, so readers that predate them can replay it.
                emitted["checks"] = [c for c in contract["checks"]
                                     if c["kind"] not in ADVISORY_KINDS]
                if len(emitted["checks"]) < len(contract["checks"]):
                    emitted["note"] = contract["note"] + "; advisory paired_batch checks ran " \
                        "in ledger mode and are left out of this contract"
                root = os.path.realpath(args.root)
                if table.startswith(root.rstrip(os.sep) + os.sep):
                    # Relative to --root, so the contract replays against the
                    # checkout it is run in, not the one it was emitted from.
                    emitted["table"] = os.path.relpath(table, root)
                refuse_input_alias(args.emit_contract, [ledger_path, table])
                if os.path.lexists(args.emit_contract) and not args.overwrite:
                    # The destination may be the analysis's extended contract
                    # (filters, the modeled table); regenerating it from the
                    # ledger would drop that work.
                    raise ContractError(
                        "--emit-contract {} already exists; nothing was written. Pass "
                        "--overwrite to replace it, or choose a new path".format(args.emit_contract))
                validate_contract(emitted, public=True)
        else:
            contract = loaded
            validate_contract(contract, public=True)
        # The checks run before anything is published.
        summaries, alerts = run_contract(contract, args.root, inputs)
        if emitted is not None:
            if os.path.isfile(table):
                # Written even when the checks block or gap: the analysis
                # extends this contract, and the alerts are reported below.
                write_atomic_json(args.emit_contract, emitted, replace=args.overwrite)
            else:
                print("contract not written: the sample table {} does not exist".format(
                    contract["table"]), file=sys.stderr)
    except (ContractError, ValueError, OSError, RecursionError) as caught:
        error = str(caught)
    code = 1 if error else exit_code(alerts)
    write_failed = None
    if args.result_json:
        # Protect declared inputs even when validation stopped before recording their identities.
        paths = [source_path] + [p for p in (args.emit_contract, table) if p]
        if isinstance(contract, dict):
            checks = contract.get("checks")
            for check in [contract] + (checks if isinstance(checks, list) else []):
                if not isinstance(check, dict):
                    continue
                if isinstance(check.get("table"), str):
                    paths.append(resolve(args.root, check["table"]))
                for role in ("reference", "namespace"):
                    spec = check.get(role)
                    if isinstance(spec, dict) and isinstance(spec.get("path"), str):
                        paths.append(resolve(args.root, spec["path"]))
        try:
            clash = os.path.realpath(args.result_json) in {os.path.realpath(p) for p in paths}
        except ValueError as caught:  # a NUL byte in a path
            print("contract error: bad path: {}".format(caught), file=sys.stderr)
            return 1
        if clash:
            print("result path must differ from the contract and all input paths", file=sys.stderr)
            return 1
        try:
            write_result(args.result_json, build_result(source_path, args.root, contract_bytes, summaries,
                                                        alerts, inputs, code, error))
        except OSError as caught:  # keep the check outcome: report first, fail after
            write_failed = "cannot write the result file {}: {}".format(args.result_json, caught.strerror or caught)
    if error:
        print("contract error: {}".format(error), file=sys.stderr)
        return 1
    if args.json:
        json.dump({"checks": summaries, "alerts": alerts}, sys.stdout, indent=1)
        print()
    else:
        print(render(summaries, alerts))
    if write_failed:
        print(write_failed, file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":
    if sys.stdout.encoding.lower().replace("-", "") != "utf8":  # an ASCII locale on Python 3.6
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, sys.stdout.encoding, "backslashreplace")
    sys.exit(main())

