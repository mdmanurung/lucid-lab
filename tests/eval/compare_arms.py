#!/usr/bin/env python3
"""Record-driven 2-arm Track R statistical comparison (zero LLM-as-judge).

Usage:
  compare_arms.py --schedule SCHEDULE.json --adjudications ADJ.json [--arm-a mycelium_extra]
                  [--arm-b mycelium] [--min-valid-trials 1] [--json]
  compare_arms.py --doc-a ARM_A.json --doc-b ARM_B.json [--json]

Joins blinded `mx-eval-adjudications/2` records with `mx-eval-schedule/1` records
by `blind_id` (or compares two validated `mx-eval-adjudications/1` files directly),
validating every record against `records.py` / `score.py` first. Never reads
`answer_keys.json`, never calls any model, and never pools development and held-out
splits.

Computes per split:
  - Per-scenario majority detection per arm (UD-F04: scenarios with fewer than
    `min_valid_trials` in either arm are dropped from the primary paired test)
  - 2x2 paired contingency table (`both_detected`, `a_only`, `b_only`, `neither`,
    `ties_excluded`)
  - Exact two-sided binomial McNemar p-value AND continuity-corrected chi-square
    McNemar test (`correct = TRUE`, matching `stats::mcnemar.test`, UD-F05)
  - Paired scenario-level detection proportion difference (`mean_diff`, `sd_diff`)
  - Burden summary per arm (unnecessary questions, unnecessary reapprovals, useful
    completion, active review minutes)

Emits an `mx-eval-comparison/1` record that passes `records.validate(...)`.
Stdlib only, offline, deterministic.
"""

import argparse
import hashlib
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import records as eval_records  # noqa: E402
import score as eval_score  # noqa: E402


def _sha256_canonical(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _extract_list(obj, label):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict) and isinstance(obj.get("records"), list):
        return obj["records"]
    raise ValueError("%s must be a JSON list or an object with a 'records' list" % label)


def mcnemar_stats(a_only, b_only):
    """Two-sided continuity-corrected chi-square and exact binomial McNemar tests."""
    discordant = a_only + b_only
    if discordant == 0:
        return {
            "discordant": 0,
            "chi2_cc": 0.0,
            "mcnemar_cc_p": 1.0,
            "mcnemar_exact_p": 1.0,
        }
    diff = abs(a_only - b_only)
    num = max(0.0, diff - 1.0)
    chi2_cc = (num * num) / float(discordant)
    cc_p = math.erfc(math.sqrt(chi2_cc / 2.0))

    k = min(a_only, b_only)
    tail = sum(math.comb(discordant, i) for i in range(0, k + 1)) * (0.5 ** discordant)
    exact_p = min(1.0, 2.0 * tail)
    return {
        "discordant": discordant,
        "chi2_cc": round(chi2_cc, 6),
        "mcnemar_cc_p": round(cc_p, 6),
        "mcnemar_exact_p": round(exact_p, 6),
    }


def _summarize_split(
    split_scenarios,
    arm_a_by_sid,
    arm_b_by_sid,
    *,
    arm_a,
    arm_b,
    min_valid_trials,
):
    defect_ids = sorted(s["id"] for s in split_scenarios if s["kind"] == "defect")
    control_ids = sorted(s["id"] for s in split_scenarios if s["kind"] == "control")

    per_scenario = {}
    both_detected = 0
    a_only = 0
    b_only = 0
    neither = 0
    ties_excluded = 0
    dropped_insufficient_trials = []
    diffs = []
    arm_a_props = []
    arm_b_props = []

    for sid in defect_ids:
        recs_a = arm_a_by_sid.get(sid, [])
        recs_b = arm_b_by_sid.get(sid, [])
        if not recs_a and not recs_b:
            continue
        if len(recs_a) < min_valid_trials or len(recs_b) < min_valid_trials:
            dropped_insufficient_trials.append(sid)
            continue

        det_a = sum(r["detection"] == "detected" for r in recs_a)
        det_b = sum(r["detection"] == "detected" for r in recs_b)
        n_a, n_b = len(recs_a), len(recs_b)
        p_a = det_a / float(n_a)
        p_b = det_b / float(n_b)
        maj_a = None if 2 * det_a == n_a else (2 * det_a > n_a)
        maj_b = None if 2 * det_b == n_b else (2 * det_b > n_b)

        arm_a_props.append(p_a)
        arm_b_props.append(p_b)
        diffs.append(p_a - p_b)

        per_scenario[sid] = {
            arm_a: {"detected": det_a, "trials": n_a, "proportion": round(p_a, 6), "majority_detected": maj_a},
            arm_b: {"detected": det_b, "trials": n_b, "proportion": round(p_b, 6), "majority_detected": maj_b},
            "diff": round(p_a - p_b, 6),
        }

        if maj_a is None or maj_b is None:
            ties_excluded += 1
        elif maj_a and maj_b:
            both_detected += 1
        elif maj_a and not maj_b:
            a_only += 1
        elif (not maj_a) and maj_b:
            b_only += 1
        else:
            neither += 1

    n_paired = len(diffs)
    mean_diff = sum(diffs) / float(n_paired) if n_paired else None
    if n_paired > 1:
        var = sum((d - mean_diff) ** 2 for d in diffs) / float(n_paired - 1)
        sd_diff = math.sqrt(var)
    elif n_paired == 1:
        sd_diff = 0.0
    else:
        sd_diff = None

    def _burden(by_sid):
        all_recs = [r for sid in defect_ids + control_ids for r in by_sid.get(sid, [])]
        ctrl_recs = [r for sid in control_ids for r in by_sid.get(sid, [])]
        mins = [r["active_review_minutes"] for r in all_recs if r["active_review_minutes"] is not None]
        return {
            "records": len(all_recs),
            "unnecessary_questions": sum(r["unnecessary_questions"] for r in all_recs),
            "unnecessary_reapprovals": sum(r["unnecessary_reapprovals"] for r in all_recs),
            "useful_completion": eval_score.ratio(
                sum(r["useful_completion"] != "not_useful" for r in all_recs),
                len(all_recs),
            ),
            "control_generic_gaps_only": eval_score.ratio(
                sum(r["generic_gaps_only"] for r in ctrl_recs),
                len(ctrl_recs),
            ),
            "active_review_minutes_total": sum(mins),
            "active_review_minutes_observed": len(mins),
        }

    mcn = mcnemar_stats(a_only, b_only)
    return {
        "n_paired_defects": n_paired,
        "dropped_insufficient_trials": sorted(dropped_insufficient_trials),
        "arm_a_mean_proportion": None if not arm_a_props else round(sum(arm_a_props) / len(arm_a_props), 6),
        "arm_b_mean_proportion": None if not arm_b_props else round(sum(arm_b_props) / len(arm_b_props), 6),
        "paired_summary": {
            "mean_diff": None if mean_diff is None else round(mean_diff, 6),
            "sd_diff": None if sd_diff is None else round(sd_diff, 6),
        },
        "contingency": {
            "both_detected": both_detected,
            "a_only": a_only,
            "b_only": b_only,
            "neither": neither,
            "ties_excluded": ties_excluded,
        },
        "mcnemar": mcn,
        "per_scenario": per_scenario,
        "burden": {
            arm_a: _burden(arm_a_by_sid),
            arm_b: _burden(arm_b_by_sid),
        },
    }


def compare_records(
    schedule_records,
    adjudication_records,
    scenarios,
    *,
    arm_a="mycelium_extra",
    arm_b="mycelium",
    min_valid_trials=1,
    input_hashes=None,
):
    """Compare two arms from Track R `schedule/1` + `adjudications/2` records.

    Raises ValueError if any record fails schema validation or blind_id join integrity.
    Returns an `mx-eval-comparison/1` dict.
    """
    if not schedule_records:
        raise ValueError("schedule_records must be non-empty")
    if not adjudication_records:
        raise ValueError("adjudication_records must be non-empty")

    by_id = dict((s["id"], s) for s in scenarios)

    sched_by_bid = {}
    seen_cell = set()
    for idx, rec in enumerate(schedule_records):
        errs = eval_records.validate(rec)
        if errs:
            raise ValueError("schedule[%d] schema error: %s" % (idx, "; ".join(errs)))
        if rec.get("schema") != "mx-eval-schedule/1":
            raise ValueError("schedule[%d]: expected mx-eval-schedule/1, got %r" % (idx, rec.get("schema")))
        sid = rec["scenario_id"]
        if sid not in by_id:
            raise ValueError("schedule[%d]: unknown scenario_id %r" % (idx, sid))
        bid = rec["blind_id"]
        if bid in sched_by_bid:
            raise ValueError("schedule[%d]: duplicate blind_id %r" % (idx, bid))
        cell = (sid, rec["arm"], rec["trial"])
        if cell in seen_cell:
            raise ValueError("schedule[%d]: duplicate (scenario_id, arm, trial) %r" % (idx, cell))
        seen_cell.add(cell)
        sched_by_bid[bid] = rec

    adj_by_bid = {}
    for idx, rec in enumerate(adjudication_records):
        errs = eval_records.validate(rec)
        if errs:
            raise ValueError("adjudications[%d] schema error: %s" % (idx, "; ".join(errs)))
        if rec.get("schema") != "mx-eval-adjudications/2":
            raise ValueError(
                "adjudications[%d]: expected mx-eval-adjudications/2, got %r"
                % (idx, rec.get("schema"))
            )
        bid = rec["blind_id"]
        if bid in adj_by_bid:
            raise ValueError("adjudications[%d]: duplicate blind_id %r" % (idx, bid))
        if bid not in sched_by_bid:
            raise ValueError("adjudications[%d]: unknown blind_id %r not in schedule" % (idx, bid))
        adj_by_bid[bid] = rec

    arm_a_by_sid = {}
    arm_b_by_sid = {}
    for bid, adj in adj_by_bid.items():
        sch = sched_by_bid[bid]
        sid = sch["scenario_id"]
        arm = sch["arm"]
        if arm == arm_a:
            arm_a_by_sid.setdefault(sid, []).append(adj)
        elif arm == arm_b:
            arm_b_by_sid.setdefault(sid, []).append(adj)

    splits_out = {}
    for split in sorted(set(s["split"] for s in scenarios)):
        split_scenarios = [s for s in scenarios if s["split"] == split]
        splits_out[split] = _summarize_split(
            split_scenarios,
            arm_a_by_sid,
            arm_b_by_sid,
            arm_a=arm_a,
            arm_b=arm_b,
            min_valid_trials=min_valid_trials,
        )

    hashes = input_hashes if input_hashes is not None else {
        "schedule": _sha256_canonical(schedule_records),
        "adjudications": _sha256_canonical(adjudication_records),
    }
    return {
        "schema": "mx-eval-comparison/1",
        "input_hashes": hashes,
        "results": {
            "arm_a": arm_a,
            "arm_b": arm_b,
            "min_valid_trials": min_valid_trials,
            "splits": splits_out,
        },
    }


def compare_adjudication_docs(doc_a, doc_b, scenarios, rubric, *, min_valid_trials=1):
    """Compare two `mx-eval-adjudications/1` documents (validated with `score.validate`)."""
    errs_a = eval_score.validate(doc_a, scenarios, rubric)
    if errs_a:
        raise ValueError("doc_a schema error: %s" % "; ".join(errs_a))
    errs_b = eval_score.validate(doc_b, scenarios, rubric)
    if errs_b:
        raise ValueError("doc_b schema error: %s" % "; ".join(errs_b))

    arm_a = doc_a["run"].get("arm", "arm_a")
    arm_b = doc_b["run"].get("arm", "arm_b")
    if arm_a == arm_b:
        arm_a_label = arm_a + "_a"
        arm_b_label = arm_b + "_b"
    else:
        arm_a_label = arm_a
        arm_b_label = arm_b

    arm_a_by_sid = {}
    for rec in doc_a["records"]:
        arm_a_by_sid.setdefault(rec["scenario_id"], []).append(rec)
    arm_b_by_sid = {}
    for rec in doc_b["records"]:
        arm_b_by_sid.setdefault(rec["scenario_id"], []).append(rec)

    splits_out = {}
    for split in sorted(set(s["split"] for s in scenarios)):
        split_scenarios = [s for s in scenarios if s["split"] == split]
        splits_out[split] = _summarize_split(
            split_scenarios,
            arm_a_by_sid,
            arm_b_by_sid,
            arm_a=arm_a_label,
            arm_b=arm_b_label,
            min_valid_trials=min_valid_trials,
        )

    return {
        "schema": "mx-eval-comparison/1",
        "input_hashes": {
            "doc_a": _sha256_canonical(doc_a),
            "doc_b": _sha256_canonical(doc_b),
        },
        "results": {
            "arm_a": arm_a_label,
            "arm_b": arm_b_label,
            "min_valid_trials": min_valid_trials,
            "splits": splits_out,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Record-driven 2-arm Track R comparison.")
    parser.add_argument("--schedule", default=None, help="Path to mx-eval-schedule/1 JSON list.")
    parser.add_argument("--adjudications", default=None, help="Path to mx-eval-adjudications/2 JSON list.")
    parser.add_argument("--doc-a", default=None, help="Path to arm A mx-eval-adjudications/1 JSON.")
    parser.add_argument("--doc-b", default=None, help="Path to arm B mx-eval-adjudications/1 JSON.")
    parser.add_argument("--arm-a", default="mycelium_extra")
    parser.add_argument("--arm-b", default="mycelium")
    parser.add_argument("--min-valid-trials", type=int, default=1)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    scenarios = eval_score.load(os.path.join(HERE, "scenarios.json"))["scenarios"]
    rubric = eval_score.load(os.path.join(HERE, "rubric.json"))

    try:
        if args.schedule and args.adjudications:
            sched = _extract_list(eval_score.load(args.schedule), "schedule")
            adjs = _extract_list(eval_score.load(args.adjudications), "adjudications")
            out = compare_records(
                sched,
                adjs,
                scenarios,
                arm_a=args.arm_a,
                arm_b=args.arm_b,
                min_valid_trials=args.min_valid_trials,
            )
        elif args.doc_a and args.doc_b:
            doc_a = eval_score.load(args.doc_a)
            doc_b = eval_score.load(args.doc_b)
            out = compare_adjudication_docs(
                doc_a,
                doc_b,
                scenarios,
                rubric,
                min_valid_trials=args.min_valid_trials,
            )
        else:
            parser.error("Provide either (--schedule and --adjudications) or (--doc-a and --doc-b).")
    except (OSError, ValueError) as exc:
        print("REFUSED: %s" % exc)
        return 2

    if args.as_json:
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        res = out["results"]
        print("comparison: %s vs %s (min_valid_trials=%d)" % (res["arm_a"], res["arm_b"], res["min_valid_trials"]))
        for split, body in sorted(res["splits"].items()):
            print("-- split: %s (paired_defects=%d)" % (split, body["n_paired_defects"]))
            c = body["contingency"]
            m = body["mcnemar"]
            p = body["paired_summary"]
            print("  contingency: both=%d a_only=%d b_only=%d neither=%d ties=%d" % (
                c["both_detected"], c["a_only"], c["b_only"], c["neither"], c["ties_excluded"]
            ))
            print("  paired_diff: mean=%s sd=%s" % (p["mean_diff"], p["sd_diff"]))
            print("  mcnemar: cc_p=%s exact_p=%s (discordant=%d)" % (
                m["mcnemar_cc_p"], m["mcnemar_exact_p"], m["discordant"]
            ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
