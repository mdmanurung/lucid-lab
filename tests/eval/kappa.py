#!/usr/bin/env python3
"""Independent 2nd-rater inter-rater reliability (Cohen's kappa + percent agreement).

Usage:
  kappa.py PRIMARY.json RESCORE.json [--field detection] [--min-fraction 0.30] [--json]

Computes unweighted Cohen's kappa (with asymptotic 95% confidence interval) and
percent agreement on the blinded re-score subset (default 30% subset check).
Fails cleanly on missing, empty, duplicate, or mismatched blind IDs.

Inputs may be either:
  - a JSON array of records (e.g., `mx-eval-adjudications/2` and `mx-eval-rescore/1`), or
  - a JSON object with a `"records"` list.

Offline, stdlib-only, never reads answer_keys.json.
"""

import argparse
import json
import math
import sys

Z_95 = 1.959963984540054


def _extract_records(obj, label):
    if isinstance(obj, dict) and isinstance(obj.get("records"), list):
        return obj["records"]
    if isinstance(obj, list):
        return obj
    raise ValueError("%s must be a JSON list of records or an object with a 'records' list" % label)


def _index_by_blind_id(records, field, label):
    if not records:
        raise ValueError("%s contains no records" % label)
    out = {}
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            raise ValueError("%s[%d]: record must be a JSON object" % (label, idx))
        bid = rec.get("blind_id")
        if not isinstance(bid, str) or not bid.strip():
            raise ValueError("%s[%d]: missing or empty 'blind_id'" % (label, idx))
        if bid in out:
            raise ValueError("%s: duplicate blind_id %r" % (label, bid))
        if field not in rec:
            raise ValueError("%s[%d] (blind_id=%r): missing rating field %r" % (label, idx, bid, field))
        val = rec[field]
        if isinstance(val, (dict, list)) or val is None:
            raise ValueError(
                "%s[%d] (blind_id=%r): field %r must be a scalar category, got %r"
                % (label, idx, bid, field, val)
            )
        out[bid] = val
    return out


def compute_kappa(primary_records, rescore_records, *, field="detection", min_fraction=0.30):
    """Compute Cohen's kappa and percent agreement on the matched blind_id subset.

    Raises ValueError on missing, empty, duplicate, or mismatched blind IDs, or when
    the re-score subset fraction falls below `min_fraction`.
    """
    primary = _index_by_blind_id(primary_records, field, "primary")
    rescore = _index_by_blind_id(rescore_records, field, "rescore")

    missing_in_primary = sorted(set(rescore) - set(primary))
    if missing_in_primary:
        raise ValueError(
            "mismatched blind_id(s) in rescore not found in primary: %s"
            % ", ".join(missing_in_primary)
        )

    matched_ids = sorted(rescore.keys())
    n_primary = len(primary)
    n_rescored = len(matched_ids)
    subset_fraction = n_rescored / float(n_primary)

    if min_fraction is not None and subset_fraction + 1e-12 < min_fraction:
        raise ValueError(
            "rescore subset fraction %.3f (%d/%d) is below required minimum %.3f"
            % (subset_fraction, n_rescored, n_primary, min_fraction)
        )

    categories = sorted(
        set(primary[b] for b in matched_ids) | set(rescore[b] for b in matched_ids),
        key=lambda x: (str(type(x).__name__), str(x)),
    )
    matrix = dict((c1, dict((c2, 0) for c2 in categories)) for c1 in categories)
    agree = 0
    for bid in matched_ids:
        v1 = primary[bid]
        v2 = rescore[bid]
        matrix[v1][v2] += 1
        if v1 == v2:
            agree += 1

    p_o = agree / float(n_rescored)
    p1 = dict((c, sum(matrix[c][c2] for c2 in categories) / float(n_rescored)) for c in categories)
    p2 = dict((c, sum(matrix[c1][c] for c1 in categories) / float(n_rescored)) for c in categories)
    p_e = sum(p1[c] * p2[c] for c in categories)

    if abs(1.0 - p_e) < 1e-12:
        kappa = None
        se = None
        ci95 = None
        degenerate = True
    else:
        kappa = (p_o - p_e) / (1.0 - p_e)
        degenerate = False
        # Fleiss-Cohen-Everitt asymptotic standard error for unweighted Cohen's kappa.
        denom = 1.0 - p_e
        term_a = 0.0
        for c in categories:
            p_ii = matrix[c][c] / float(n_rescored)
            term_a += p_ii * ((1.0 - (p1[c] + p2[c]) * (1.0 - kappa)) ** 2)
        term_b = 0.0
        for c1 in categories:
            for c2 in categories:
                if c1 == c2:
                    continue
                p_ij = matrix[c1][c2] / float(n_rescored)
                term_b += p_ij * ((p1[c2] + p2[c1]) ** 2)
        term_b *= (1.0 - kappa) ** 2
        term_c = (kappa - p_e * (1.0 - kappa)) ** 2
        var_k = max(0.0, (term_a + term_b - term_c) / (n_rescored * (denom ** 2)))
        se = math.sqrt(var_k)
        ci95 = [round(max(-1.0, kappa - Z_95 * se), 6), round(min(1.0, kappa + Z_95 * se), 6)]

    return {
        "schema": "mx-eval-kappa/1",
        "field": field,
        "n_primary": n_primary,
        "n_rescored": n_rescored,
        "subset_fraction": round(subset_fraction, 6),
        "agreements": agree,
        "disagreements": n_rescored - agree,
        "percent_agreement": round(p_o, 6),
        "expected_agreement": round(p_e, 6),
        "cohens_kappa": None if kappa is None else round(kappa, 6),
        "se_kappa": None if se is None else round(se, 6),
        "ci95": ci95,
        "degenerate_marginals": degenerate,
        "categories": categories,
        "confusion_matrix": dict(
            (str(c1), dict((str(c2), matrix[c1][c2]) for c2 in categories))
            for c1 in categories
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compute Cohen's kappa and percent agreement on a blinded re-score subset."
    )
    parser.add_argument("primary", help="Path to primary adjudication JSON.")
    parser.add_argument("rescore", help="Path to 2nd-rater / re-score JSON.")
    parser.add_argument("--field", default="detection", help="Categorical field to compare (default: detection).")
    parser.add_argument(
        "--min-fraction",
        type=float,
        default=0.30,
        help="Minimum re-score subset fraction (default: 0.30; set 0 to disable).",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
    args = parser.parse_args(argv)

    try:
        with open(args.primary, encoding="utf-8") as handle:
            primary_records = _extract_records(json.load(handle), "primary")
        with open(args.rescore, encoding="utf-8") as handle:
            rescore_records = _extract_records(json.load(handle), "rescore")
        result = compute_kappa(
            primary_records,
            rescore_records,
            field=args.field,
            min_fraction=args.min_fraction,
        )
    except (OSError, ValueError) as exc:
        print("REFUSED: %s" % exc)
        return 2

    if args.as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print("field: %s" % result["field"])
        print("subset: %d/%d (%.1f%%)" % (
            result["n_rescored"], result["n_primary"], 100.0 * result["subset_fraction"]
        ))
        print("percent_agreement: %.3f (%d/%d)" % (
            result["percent_agreement"], result["agreements"], result["n_rescored"]
        ))
        if result["cohens_kappa"] is None:
            print("cohens_kappa: undefined (degenerate single-category marginals)")
        else:
            print("cohens_kappa: %.3f (95%% CI [%.3f, %.3f])" % (
                result["cohens_kappa"], result["ci95"][0], result["ci95"][1]
            ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
